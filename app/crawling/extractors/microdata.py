"""Извлекает товары и цены из микроразметки страницы."""

from dataclasses import dataclass, field
from html.parser import HTMLParser

from app.crawling.extractors.json_ld import products_from_nodes
from app.crawling.extractors.models import ExtractedProduct
from app.storage.models.enums import ExtractionMethod

EXTRACTOR_VERSION = "microdata-1"


VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


VALUE_ATTRIBUTES = ("content", "datetime", "href", "src", "data")


@dataclass
class _Item:
    """Хранит тип и свойства одного блока микроразметки товара."""

    types: list[str] = field(default_factory=list)
    props: dict[str, list[object]] = field(default_factory=dict)
    element_id: str = ""


@dataclass
class _Frame:
    """Открытый элемент: либо граница item'а, либо значение свойства родителя."""

    tag: str
    attributes: dict[str, str | None]
    item: _Item | None = None
    owner: _Item | None = None
    prop_name: str | None = None
    attach_to: tuple[_Item, list[str]] | None = None
    text: list[str] = field(default_factory=list)


def _collapse(text: str) -> str | None:
    """Текст элемента → одна строка без лишних пробелов; пусто → None."""
    return " ".join(text.split()) or None


def _attribute_value(attributes: dict[str, str | None]) -> str | None:
    """Значение свойства из атрибута: meta[content], link[href], img[src] и подобные."""
    for name in VALUE_ATTRIBUTES:
        value = (attributes.get(name) or "").strip()
        if value:
            return value
    return None


class _MicrodataParser(HTMLParser):
    """Собирает свойства товаров из микроразметки страницы."""

    def __init__(self) -> None:
        """Подготавливает разборщик микроразметки товара."""
        super().__init__(convert_charrefs=True)
        self.roots: list[_Item] = []
        self.frames: list[_Frame] = []

    def _current_item(self) -> _Item | None:
        """Находит ближайший открытый блок с данными о товаре."""
        for frame in reversed(self.frames):
            if frame.item is not None:
                return frame.item
        return None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Читает свойства товара из тега страницы."""
        attributes = dict(attrs)
        itemprop = (attributes.get("itemprop") or "").split()
        owner = self._current_item()

        if "itemscope" in attributes:
            item = _Item(
                types=(attributes.get("itemtype") or "").split(),
                
                element_id=(attributes.get("id") or ""),
            )
            frame = _Frame(tag=tag, attributes=attributes, item=item)
            if owner is None:
                self.roots.append(item)
            elif itemprop:
                frame.attach_to = (owner, itemprop)
            self.frames.append(frame)
            return

        if itemprop and owner is not None:
            frame = _Frame(tag=tag, attributes=attributes, owner=owner, prop_name=itemprop[0])
        else:
            frame = _Frame(tag=tag, attributes=attributes)

        if tag in VOID_TAGS:
            self._finish(frame)
            return
        self.frames.append(frame)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Читает одиночный тег и сразу завершает его обработку."""
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        """Собирает текст из открытых полей товара."""
        for frame in self.frames:
            if frame.prop_name is not None and frame.item is None:
                frame.text.append(data)

    def handle_endtag(self, tag: str) -> None:
        """Завершает чтение свойств при закрытии тега."""
        if tag in VOID_TAGS:
            return
        index = next(
            (i for i in range(len(self.frames) - 1, -1, -1) if self.frames[i].tag == tag),
            None,
        )
        if index is None:
            return
        while len(self.frames) > index:
            self._finish(self.frames.pop())

    def _finish(self, frame: _Frame) -> None:
        """Передаёт собранные сведения о товаре родительскому блоку."""
        if frame.item is not None:
            if frame.attach_to is not None:
                owner, names = frame.attach_to
                for name in names:
                    owner.props.setdefault(name, []).append(frame.item)
            return
        if frame.owner is None or frame.prop_name is None:
            return
        value = _attribute_value(frame.attributes) or _collapse("".join(frame.text))
        if value:
            frame.owner.props.setdefault(frame.prop_name, []).append(value)


def _to_node(item: _Item) -> dict:
    """Приводит микроразметку к общему виду для дальнейшей обработки."""
    node: dict[str, object] = {}
    if item.types:
        node["@type"] = item.types[0] if len(item.types) == 1 else list(item.types)
    for name, values in item.props.items():
        resolved = [_to_node(value) if isinstance(value, _Item) else value for value in values]
        if resolved:
            node[name] = resolved[0] if len(resolved) == 1 else resolved
    if item.element_id:
        
        node.setdefault("identifier", _anchor_id(item.element_id))
    return node


def _anchor_id(element_id: str) -> str:
    """`review-rv-0042` → `rv-0042`: якорь нужен и в URL, и как внешний id."""
    prefix = "review-"
    return element_id[len(prefix) :] if element_id.startswith(prefix) else element_id


def extract_products(html: str, page_url: str) -> list[ExtractedProduct]:
    """Ищет карточки товаров в микроразметке страницы."""
    parser = _MicrodataParser()
    parser.feed(html)
    parser.close()
    nodes = [_to_node(root) for root in parser.roots]
    return products_from_nodes(nodes, page_url, method=ExtractionMethod.MICRODATA)
