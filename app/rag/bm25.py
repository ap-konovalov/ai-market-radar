"""Ищет тексты по словам, которые встречаются в запросе."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

from app.rag.schema import Chunk, SearchFilters


_TOKEN = re.compile(r"[0-9a-zа-яё]+", re.IGNORECASE)


def tokenize(text: str) -> list[str]:
    """Разбивает текст на слова и приводит их к нижнему регистру."""
    return _TOKEN.findall(text.lower())


class Bm25Index:
    """Ищет фрагменты текста по совпадающим словам."""

    def __init__(self, chunks: Sequence[Chunk], *, k1: float = 1.5, b: float = 0.75) -> None:
        """Создаёт поиск по словам в текстах."""
        self._chunks = list(chunks)
        self.k1 = k1
        self.b = b
        self._doc_tokens = [tokenize(chunk.text) for chunk in self._chunks]
        self._doc_len = [len(tokens) for tokens in self._doc_tokens]
        self._avg_len = (sum(self._doc_len) / len(self._doc_len)) if self._doc_len else 0.0
        self._doc_freq: Counter[str] = Counter()
        self._term_freq: list[Counter[str]] = []
        for tokens in self._doc_tokens:
            counts = Counter(tokens)
            self._term_freq.append(counts)
            for term in counts:
                self._doc_freq[term] += 1
        self._n_docs = len(self._chunks)

    def _idf(self, term: str) -> float:
        """Даёт больший вес редким словам и меньший — частым."""
        df = self._doc_freq.get(term, 0)
        return math.log(1 + (self._n_docs - df + 0.5) / (df + 0.5))

    def search(self, query: str, filters: SearchFilters, limit: int) -> list[tuple[Chunk, float]]:
        """Находит подходящие тексты и ставит выше те, где больше совпадений."""
        terms = tokenize(query)
        if not terms:
            return []
        scored: list[tuple[Chunk, float]] = []
        for chunk, counts, length in zip(
            self._chunks, self._term_freq, self._doc_len, strict=True
        ):
            if not filters.matches(chunk):
                continue
            score = 0.0
            for term in terms:
                tf = counts.get(term, 0)
                if tf == 0:
                    continue
                denom = tf + self.k1 * (1 - self.b + self.b * (length / self._avg_len or 1))
                score += self._idf(term) * (tf * (self.k1 + 1)) / (denom or 1)
            if score > 0:
                scored.append((chunk, score))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:limit]
