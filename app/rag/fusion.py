"""Объединяет результаты поиска по словам и по смыслу."""

from __future__ import annotations

from collections.abc import Sequence

from app.rag.schema import Chunk


def reciprocal_rank_fusion(
    ranked_lists: Sequence[tuple[str, Sequence[str]]],
    *,
    k: int = 60,
    weights: Sequence[float] | None = None,
) -> list[tuple[str, float]]:
    """Объединяет результаты нескольких поисков и сортирует их по общему месту в списках."""
    if weights is None:
        weights = [1.0] * len(ranked_lists)
    scores: dict[str, float] = {}
    for (_, ids), weight in zip(ranked_lists, weights, strict=True):
        for rank, doc_id in enumerate(ids):
            scores[doc_id] = scores.get(doc_id, 0.0) + weight * (1.0 / (k + rank + 1))
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)


def fuse_chunks(
    dense: Sequence[tuple[Chunk, float]],
    lexical: Sequence[tuple[Chunk, float]],
    *,
    k: int = 60,
    limit: int,
) -> list[tuple[Chunk, float]]:
    """Объединяет результаты поиска по словам и по смыслу."""
    by_id: dict[str, Chunk] = {}
    for chunk, _ in dense:
        by_id.setdefault(chunk.chunk_id, chunk)
    for chunk, _ in lexical:
        by_id.setdefault(chunk.chunk_id, chunk)
    fused = reciprocal_rank_fusion(
        [
            ("dense", [chunk.chunk_id for chunk, _ in dense]),
            ("lexical", [chunk.chunk_id for chunk, _ in lexical]),
        ],
        k=k,
    )
    return [(by_id[doc_id], score) for doc_id, score in fused[:limit]]
