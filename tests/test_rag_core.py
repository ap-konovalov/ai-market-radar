"""Чистые модули RAG: chunking, BM25, RRF, эмбеддер и метрики — без сети и Docker."""

from datetime import date

from app.rag.bm25 import Bm25Index, tokenize
from app.rag.chunking import strip_templates, template_sentences
from app.rag.embedder import HashingEmbedder
from app.rag.fusion import reciprocal_rank_fusion
from app.rag.schema import Chunk, SearchFilters


def _chunk(chunk_id: str, text: str, *, project="A", aspects=None, source_id="s1") -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        project_id=project,
        document_type="review",
        source_id=source_id,
        source_title="Источник",
        source_url=f"http://x/{chunk_id}",
        date=date(2026, 1, 1),
        text=text,
        aspects=aspects or [],
    )


def test_template_sentences_removes_repeated_lines() -> None:
    """Часто повторяющееся предложение считается шаблоном и вычитается из текста."""
    docs = [
        ["Брали альбом в подарок.", "Сроки сорвали."],
        ["Брали альбом в подарок.", "Кожа хорошая."],
        ["Брали альбом в подарок.", "Доставка быстрая."],
        ["Брали альбом в подарок.", "Упаковка помялась."],
    ]
    templates = template_sentences(docs, df_threshold=0.5)
    assert "брали альбом в подарок." in templates
    stripped = strip_templates("Брали альбом в подарок. Сроки сорвали.", templates)
    assert stripped == "Сроки сорвали."


def test_strip_templates_keeps_text_when_all_template() -> None:
    """Если весь текст — шаблон, он не обнуляется: отзыв всё равно должен индексироваться."""
    templates = frozenset({"брали альбом в подарок."})
    assert strip_templates("Брали альбом в подарок.", templates) == "Брали альбом в подарок."


def test_bm25_ranks_matching_document_higher() -> None:
    """Документ с искомыми словами получает ненулевой score и стоит выше остальных."""
    chunks = [
        _chunk("a", "Сроки изготовления сорвали, подарок не успел"),
        _chunk("b", "Доставка быстрая, курьер позвонил заранее"),
        _chunk("c", "Кожа плотная и приятная"),
    ]
    index = Bm25Index(chunks)
    results = index.search("сроки изготовления", SearchFilters(project_id="A"), limit=3)
    assert results
    assert results[0][0].chunk_id == "a"
    assert all(score > 0 for _, score in results)


def test_bm25_respects_project_isolation() -> None:
    """Лексический поиск не возвращает чужой проект даже при совпадении слов."""
    chunks = [
        _chunk("a", "сроки изготовления сорвали", project="A"),
        _chunk("b", "сроки изготовления сорвали", project="B"),
    ]
    index = Bm25Index(chunks)
    results = index.search("сроки", SearchFilters(project_id="A"), limit=5)
    assert {chunk.chunk_id for chunk, _ in results} == {"a"}


def test_tokenize_lowercases_and_strips_punctuation() -> None:
    assert tokenize("Сроки, изготовления!") == ["сроки", "изготовления"]


def test_rrf_merges_two_lists() -> None:
    """Фрагмент, который оба списка поставили высоко, оказывается первым."""
    fused = reciprocal_rank_fusion(
        [("dense", ["x", "a", "b"]), ("lexical", ["a", "x", "c"])],
        k=60,
    )
    order = [doc_id for doc_id, _ in fused]
    # x: 1-е и 2-е места; a: 2-е и 1-е — суммы почти равны, но оба выше остальных.
    assert set(order[:2]) == {"x", "a"}
    assert order[-1] == "c"


def test_rrf_weights_shift_ranking() -> None:
    """Вес списка меняет порядок: при перекосе в lexical его лидер выходит вперёд."""
    fused = reciprocal_rank_fusion(
        [("dense", ["x", "y"]), ("lexical", ["y", "x"])],
        k=60,
        weights=[0.1, 1.0],
    )
    assert fused[0][0] == "y"


def test_hashing_embedder_is_deterministic() -> None:
    """Один и тот же текст даёт один и тот же вектор: воспроизводимость тестов."""
    embedder = HashingEmbedder(dim=64)
    first = embedder.embed_query("сроки изготовления")
    second = embedder.embed_query("сроки изготовления")
    assert first == second
    assert len(first) == 64


