"""Находит карточки, которые относятся к одному товару."""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.normalization import (
    ConfigKeys,
    ReferenceConfig,
    extract_config_keys,
    normalize_brand,
    normalize_gtin,
    normalize_identifier,
    normalize_name,
    resolve_reference_config,
)
from app.catalog.taxonomy import TAXONOMY, category_for
from app.storage.models import Category, CategoryMapping, Product, ProductListing, ProductMatch
from app.storage.models.enums import MatchRelation, MatchStatus, MatchType


@dataclass(frozen=True)
class ListingProfile:
    """Сравнимый вид карточки: только то, что участвует в решении о совпадении."""

    listing_id: uuid.UUID
    source_id: uuid.UUID
    title: str
    title_norm: str
    brand_norm: str | None
    gtin: str | None
    mpn_norm: str | None
    model_norm: str | None
    keys: ConfigKeys
    rc: ReferenceConfig | None

    def signature(self) -> tuple[object, ...] | None:
        """Группировочный ключ «похожих»: тип + формат + материал + объём, если известны."""
        if not self.keys.product_type or not self.keys.format:
            return None
        return (
            self.keys.product_type,
            self.keys.format,
            self.keys.cover_material,
            self.keys.volume_pages,
        )


def _config_from_listing(listing: ProductListing) -> ConfigKeys:
    """Ключи конфигурации, посчитанные при сборе, а если их нет — из названия и атрибутов."""
    stored = (listing.attributes_raw_json or {}).get("config")
    if isinstance(stored, dict) and stored:
        return ConfigKeys(
            product_type=stored.get("product_type"),
            format=stored.get("format"),
            cover_material=stored.get("cover_material"),
            volume_pages=stored.get("volume_pages"),
            personalization=stored.get("personalization"),
        )
    return extract_config_keys(
        title=listing.title_raw,
        category=listing.category_raw,
        attributes=(listing.attributes_raw_json or {}).get("config_attributes"),
    )


def build_profile(listing: ProductListing) -> ListingProfile:
    """Карточка → профиль для каскада."""
    keys = _config_from_listing(listing)
    return ListingProfile(
        listing_id=listing.id,
        source_id=listing.source_id,
        title=listing.title_raw,
        title_norm=normalize_name(listing.title_raw),
        brand_norm=normalize_brand(listing.brand_raw),
        gtin=normalize_gtin(listing.gtin),
        mpn_norm=normalize_identifier(listing.mpn),
        model_norm=normalize_identifier(listing.model_raw),
        keys=keys,
        rc=resolve_reference_config(keys),
    )


@dataclass(frozen=True)
class Decision:
    """Решение по паре карточек и всё, на чём оно держится."""

    relation: MatchRelation
    match_type: MatchType
    score: float
    status: MatchStatus
    explanation: str


def decide(a: ListingProfile, b: ListingProfile) -> Decision | None:
    """Каскад для одной пары. None — товары несопоставимы и не «похожи»."""
    if a.gtin and a.gtin == b.gtin:
        return Decision(
            MatchRelation.EXACT,
            MatchType.EXACT_GTIN,
            1.0,
            MatchStatus.CONFIRMED,
            f"одинаковый GTIN {a.gtin}",
        )
    if (
        a.mpn_norm
        and a.mpn_norm == b.mpn_norm
        and a.brand_norm
        and a.brand_norm == b.brand_norm
    ):
        return Decision(
            MatchRelation.EXACT,
            MatchType.EXACT_MPN_BRAND,
            0.95,
            MatchStatus.SUGGESTED,
            f"одинаковый артикул {a.mpn_norm} и бренд «{a.brand_norm}»",
        )
    if (
        a.model_norm
        and a.model_norm == b.model_norm
        and a.brand_norm
        and a.brand_norm == b.brand_norm
    ):
        return Decision(
            MatchRelation.EXACT,
            MatchType.BRAND_MODEL,
            0.9,
            MatchStatus.SUGGESTED,
            f"одинаковые бренд и модель {a.model_norm}",
        )

    if a.rc is not None and b.rc is not None and a.rc.id == b.rc.id:
        return Decision(
            MatchRelation.COMPARABLE,
            MatchType.ATTRIBUTE_SIMILARITY,
            0.8,
            MatchStatus.SUGGESTED,
            f"одинаковая эталонная конфигурация {a.rc.id}: "
            f"{_config_text(a.keys)}",
        )

    
    sig_a, sig_b = a.signature(), b.signature()
    if (
        sig_a is not None
        and sig_b is not None
        and a.keys.product_type == b.keys.product_type
        and a.keys.format == b.keys.format
        and sig_a != sig_b
    ):
        return Decision(
            MatchRelation.SIMILAR,
            MatchType.ATTRIBUTE_SIMILARITY,
            0.5,
            MatchStatus.SUGGESTED,
            f"похожие, но не идентичные: {_config_text(a.keys)} против {_config_text(b.keys)}",
        )
    return None


def _config_text(keys: ConfigKeys) -> str:
    """Ключи конфигурации по-человечески — для explanation пары."""
    parts = []
    if keys.product_type:
        parts.append(f"тип {keys.product_type}")
    if keys.format:
        parts.append(f"формат {keys.format}")
    if keys.cover_material:
        parts.append(f"материал {keys.cover_material}")
    if keys.volume_pages is not None:
        parts.append(f"объём {keys.volume_pages}")
    if keys.personalization:
        parts.append(f"персонализация {keys.personalization}")
    return ", ".join(parts) or "характеристики не извлечены"


def _fingerprint(a: ListingProfile, b: ListingProfile) -> str:
    """Отпечаток входных данных пары: при нём решение не переспрашивается заново."""
    import hashlib

    payload = "|".join(
        [
            a.gtin or "",
            b.gtin or "",
            a.mpn_norm or "",
            b.mpn_norm or "",
            a.brand_norm or "",
            b.brand_norm or "",
            a.model_norm or "",
            b.model_norm or "",
            str(a.keys.as_dict()),
            str(b.keys.as_dict()),
            a.title_norm,
            b.title_norm,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class MatchSummary:
    """Что сделал один прогон сопоставления."""

    exact_groups: int = 0
    comparable_groups: int = 0
    similar_pairs: int = 0
    confirmed: int = 0
    suggested: int = 0
    skipped_reviewed: int = 0
    listings_linked: int = 0
    by_relation: dict[str, int] = field(default_factory=dict)
    error: str | None = None


def _existing_match(
    db: Session, listing_a: uuid.UUID, listing_b: uuid.UUID
) -> ProductMatch | None:
    """Пара хранится в одном порядке: меньший id всегда первый."""
    first, second = sorted((listing_a, listing_b))
    return db.scalar(
        select(ProductMatch).where(
            ProductMatch.listing_a_id == first, ProductMatch.listing_b_id == second
        )
    )


def _upsert_match(
    db: Session,
    *,
    project_id: uuid.UUID,
    a: ListingProfile,
    b: ListingProfile,
    decision: Decision,
    product_id: uuid.UUID | None,
    summary: MatchSummary,
) -> ProductMatch:
    """Создаёт или обновляет журнал пары. Решение человека при неизменных данных не трогается."""
    first, second = sorted((a.listing_id, b.listing_id))
    fingerprint = _fingerprint(a, b)
    match = _existing_match(db, first, second)
    if match is None:
        match = ProductMatch(
            project_id=project_id,
            listing_a_id=first,
            listing_b_id=second,
            match_type=decision.match_type,
            relation=decision.relation,
            match_score=round(decision.score, 3),
            status=decision.status,
            explanation=decision.explanation,
            fingerprint=fingerprint,
            product_id=product_id,
        )
        db.add(match)
        db.flush()
    else:
        reviewed = match.status is not MatchStatus.SUGGESTED
        changed = match.fingerprint != fingerprint
        if reviewed and not changed:
            
            summary.skipped_reviewed += 1
            return match
        match.match_type = decision.match_type
        match.relation = decision.relation
        match.match_score = round(decision.score, 3)
        match.explanation = decision.explanation
        match.fingerprint = fingerprint
        if not reviewed:
            match.status = decision.status
        match.product_id = product_id
    if match.status is MatchStatus.CONFIRMED:
        summary.confirmed += 1
    else:
        summary.suggested += 1
    key = match.relation.value
    summary.by_relation[key] = summary.by_relation.get(key, 0) + 1
    return match


def _link(db: Session, listing_ids: list[uuid.UUID], product_id: uuid.UUID) -> int:
    """Проставляет product_id всем карточкам группы; возвращает число изменённых."""
    if not listing_ids:
        return 0
    listings = db.scalars(select(ProductListing).where(ProductListing.id.in_(listing_ids)))
    changed = 0
    for listing in listings:
        if listing.product_id != product_id:
            listing.product_id = product_id
            changed += 1
    return changed


def _group_product(
    db: Session,
    *,
    project_id: uuid.UUID,
    profiles: list[ListingProfile],
    gtin: str | None,
    group_key: str | None,
    represent_key: str,
) -> Product:
    """Находит или создаёт канонический товар группы."""
    if gtin is not None:
        product = db.scalar(
            select(Product).where(Product.project_id == project_id, Product.gtin == gtin)
        )
        if product is not None:
            return product
    if group_key is not None:
        product = db.scalar(
            select(Product).where(
                Product.project_id == project_id, Product.product_group_key == group_key
            )
        )
        if product is not None:
            return product
    head = profiles[0]
    product = Product(
        project_id=project_id,
        gtin=gtin,
        brand=head.brand_norm,
        normalized_brand=head.brand_norm,
        normalized_name=represent_key,
        product_group_key=group_key,
        attributes_json=(head.keys.as_dict() if head.rc else {}),
    )
    db.add(product)
    db.flush()
    return product


def match_project(db: Session, *, project_id: uuid.UUID) -> MatchSummary:
    """Прогоняет каскад по всем карточкам проекта и обновляет журнал решений."""
    summary = MatchSummary()
    listings = list(
        db.scalars(
            select(ProductListing)
            .join(ProductListing.source)
            .where(ProductListing.source.has(project_id=project_id))
            .order_by(ProductListing.id)
        )
    )
    profiles = {listing.id: build_profile(listing) for listing in listings}
    
    assigned: set[uuid.UUID] = {
        listing.id for listing in listings if listing.product_id and not profiles[listing.id].gtin
    }
    _ensure_taxonomy(db, project_id)

    def take(predicate_groups: dict[object, list[ListingProfile]]) -> list[list[ListingProfile]]:
        groups = []
        for group in predicate_groups.values():
            fresh = [p for p in group if p.listing_id not in assigned]
            if len(fresh) >= 2 or (len(fresh) == 1 and group[0].gtin):
                groups.append(fresh)
        return groups

    
    by_gtin: dict[str, list[ListingProfile]] = {}
    for profile in profiles.values():
        if profile.gtin:
            by_gtin.setdefault(profile.gtin, []).append(profile)
    for gtin, group in by_gtin.items():
        members = [p for p in group if p.listing_id not in assigned]
        if not members:
            continue
        product = _group_product(
            db, project_id=project_id, profiles=members, gtin=gtin,
            group_key=None, represent_key=members[0].title_norm,
        )
        summary.listings_linked += _link(db, [p.listing_id for p in members], product.id)
        for member in members:
            assigned.add(member.listing_id)
        head = members[0]
        for other in members[1:]:
            decision = decide(head, other)
            if decision is None:
                continue
            _upsert_match(
                db, project_id=project_id, a=head, b=other,
                decision=decision, product_id=product.id, summary=summary,
            )
        summary.exact_groups += 1

    
    for kind, key_fn in (
        ("mpn", lambda p: (p.brand_norm, p.mpn_norm) if p.mpn_norm and p.brand_norm else None),
        ("model", lambda p: (
            (p.brand_norm, p.model_norm) if p.model_norm and p.brand_norm else None
        )),
    ):
        buckets: dict[object, list[ListingProfile]] = {}
        for profile in profiles.values():
            if profile.listing_id in assigned:
                continue
            key = key_fn(profile)
            if key is not None:
                buckets.setdefault(key, []).append(profile)
        for group in buckets.values():
            if len(group) < 2:
                continue
            product = _group_product(
                db, project_id=project_id, profiles=group, gtin=None,
                group_key=(
                    f"{kind}:{group[0].brand_norm}:"
                    f"{group[0].mpn_norm or group[0].model_norm}"
                ),
                represent_key=group[0].title_norm,
            )
            
            for member in group:
                assigned.add(member.listing_id)
            for index, member in enumerate(group):
                if index == 0:
                    continue
                decision = decide(group[0], member)
                if decision is None:
                    continue
                _upsert_match(
                    db, project_id=project_id, a=group[0], b=member,
                    decision=decision, product_id=product.id, summary=summary,
                )
            summary.exact_groups += 1

    
    
    
    by_rc: dict[str, list[ListingProfile]] = {}
    for profile in profiles.values():
        if profile.listing_id in assigned or profile.rc is None:
            continue
        by_rc.setdefault(profile.rc.id, []).append(profile)
    for rc_id, group in by_rc.items():
        if len(group) < 2:
            continue
        product = _group_product(
            db, project_id=project_id, profiles=group, gtin=None,
            group_key=f"rc:{rc_id}", represent_key=group[0].title_norm,
        )
        for member in group[1:]:
            decision = decide(group[0], member)
            if decision is None or decision.relation is not MatchRelation.COMPARABLE:
                continue
            _upsert_match(
                db, project_id=project_id, a=group[0], b=member,
                decision=decision, product_id=product.id, summary=summary,
            )
        summary.comparable_groups += 1

    
    
    by_type_format: dict[tuple, list[ListingProfile]] = {}
    for profile in profiles.values():
        if profile.keys.product_type and profile.keys.format:
            key = (profile.keys.product_type, profile.keys.format)
            by_type_format.setdefault(key, []).append(profile)
    for group in by_type_format.values():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                if profiles[group[i].listing_id].listing_id == group[j].listing_id:
                    continue
                decision = decide(group[i], group[j])
                if decision is None or decision.relation is not MatchRelation.SIMILAR:
                    continue
                _upsert_match(
                    db, project_id=project_id, a=group[i], b=group[j],
                    decision=decision, product_id=None, summary=summary,
                )
                summary.similar_pairs += 1

    _apply_categories(db, project_id=project_id, profiles=profiles)
    _recheck_reviewed(db, project_id=project_id, profiles=profiles, summary=summary)
    db.commit()
    return summary


def _recheck_reviewed(
    db: Session,
    *,
    project_id: uuid.UUID,
    profiles: dict[uuid.UUID, ListingProfile],
    summary: MatchSummary,
) -> None:
    """Перепроверяет уже принятые решения: при изменении данных пара снова ждёт решения.

    «Не переспрашивать» относится к неизменным данным. Если название, артикул или
    конфигурация поменялись — отпечаток не совпадёт, и решение переоткрывается.
    """
    reviewed = db.scalars(
        select(ProductMatch).where(
            ProductMatch.project_id == project_id,
            ProductMatch.status != MatchStatus.SUGGESTED,
        )
    )
    for match in reviewed:
        a = profiles.get(match.listing_a_id)
        b = profiles.get(match.listing_b_id)
        if a is None or b is None:
            continue
        if _fingerprint(a, b) == match.fingerprint:
            continue
        decision = decide(a, b)
        if decision is None:
            match.status = MatchStatus.SUGGESTED
            match.explanation = "данные карточек изменились — нужно решение заново"
            summary.suggested += 1
            continue
        match.status = MatchStatus.SUGGESTED
        match.relation = decision.relation
        match.match_type = decision.match_type
        match.match_score = round(decision.score, 3)
        match.explanation = decision.explanation
        match.fingerprint = _fingerprint(a, b)
        summary.suggested += 1


def _ensure_taxonomy(db: Session, project_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """Загружает подкатегории проекта один раз; возвращает slug → id."""
    existing = {
        category.slug: category.id
        for category in db.scalars(select(Category).where(Category.project_id == project_id))
    }
    for node in TAXONOMY:
        if node["slug"] in existing:
            continue
        category = Category(project_id=project_id, slug=node["slug"], name=node["name"])
        db.add(category)
        db.flush()
        existing[node["slug"]] = category.id
    return existing


def _apply_categories(
    db: Session, *, project_id: uuid.UUID, profiles: dict[uuid.UUID, ListingProfile]
) -> None:
    """Сырые категории сайтов → подкатегории таксономии; товар получает category_id."""
    slugs = _ensure_taxonomy(db, project_id)
    listings = {
        listing.id: listing
        for listing in db.scalars(select(ProductListing).where(ProductListing.id.in_(profiles)))
    }
    seen: set[tuple[uuid.UUID, str]] = set()
    for listing_id, profile in profiles.items():
        slug = category_for(profile.keys, listings[listing_id].category_raw)
        if slug is None or slug not in slugs:
            continue
        raw = listings[listing_id].category_raw or profile.keys.product_type or ""
        key = raw.strip().lower()[:300]
        if (profile.source_id, key) in seen:
            continue
        seen.add((profile.source_id, key))
        _upsert_mapping(
            db,
            project_id=project_id,
            source_id=profile.source_id,
            category_raw=key,
            category_id=slugs[slug],
        )
        if listings[listing_id].product_id is not None:
            product = db.get(Product, listings[listing_id].product_id)
            if product is not None and product.category_id is None:
                product.category_id = slugs[slug]


def _upsert_mapping(
    db: Session,
    *,
    project_id: uuid.UUID,
    source_id: uuid.UUID,
    category_raw: str,
    category_id: uuid.UUID,
) -> None:
    """Сохраняет связь между категорией сайта и категорией проекта."""
    key = category_raw.strip().lower()[:300]
    existing = db.scalar(
        select(CategoryMapping).where(
            CategoryMapping.source_id == source_id, CategoryMapping.category_raw == key
        )
    )
    if existing is None:
        db.add(
            CategoryMapping(
                project_id=project_id,
                source_id=source_id,
                category_raw=key,
                category_id=category_id,
                method="rule",
                status="confirmed",
            )
        )
    else:
        existing.category_id = category_id
