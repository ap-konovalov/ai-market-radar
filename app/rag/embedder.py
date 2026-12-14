"""Преобразует текст в числа, чтобы находить похожие по смыслу фрагменты."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from typing import Protocol

import numpy as np


class Embedder(Protocol):
    """Контракт эмбеддера: размерность и два способа получить векторы."""

    dim: int
    name: str

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        """Преобразует тексты документов в числовые описания их смысла."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """Преобразует запрос в числовое описание его смысла."""
        ...


def _l2_normalize(vector: np.ndarray) -> np.ndarray:
    """Косинус через скалярное произведение: длина вектора приводится к 1."""
    norm = float(np.linalg.norm(vector))
    if norm == 0.0:
        return vector
    return vector / norm


class E5Embedder:
    """Обёртка над `fastembed.TextEmbedding` для модели e5. Модель грузится лениво и один раз."""

    def __init__(
        self,
        model_name: str = "intfloat/multilingual-e5-large",
        *,
        dim: int = 1024,
        cache_path: str | None = None,
        threads: int | None = None,
        batch_size: int = 32,
    ) -> None:
        """Подготавливает модель для поиска похожих по смыслу текстов."""
        self.name = model_name
        self.dim = dim
        self._cache_path = cache_path
        self._threads = threads
        self._batch_size = batch_size
        self._model = None

    def _resolve_model(self):
        """Загружает модель при первом поиске, а не заранее."""
        if self._model is None:
            import os

            from fastembed import TextEmbedding

            if self._cache_path:
                os.environ.setdefault("FASTEMBED_CACHE_PATH", self._cache_path)
            kwargs: dict = {"batch_size": self._batch_size}
            if self._threads:
                kwargs["threads"] = self._threads
            self._model = TextEmbedding(self.name, **kwargs)
        return self._model

    @staticmethod
    def _passage(text: str) -> str:
        """Готовит текст документа к поиску по смыслу."""
        return f"passage: {text}"

    @staticmethod
    def _query(text: str) -> str:
        """Готовит запрос к поиску по смыслу."""
        return f"query: {text}"

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        """Преобразует документы в числовые описания их смысла."""
        model = self._resolve_model()
        vectors = model.embed([self._passage(text) for text in texts], batch_size=self._batch_size)
        return [_l2_normalize(np.asarray(vec, dtype=np.float32)).tolist() for vec in vectors]

    def embed_query(self, text: str) -> list[float]:
        """Преобразует запрос в числовое описание его смысла."""
        model = self._resolve_model()
        vector = next(iter(model.query_embed([self._query(text)])))
        return _l2_normalize(np.asarray(vector, dtype=np.float32)).tolist()


class HashingEmbedder:
    """Детерминированный эмбеддер на хешах слов: без сети и модели, для тестов и офлайна."""

    def __init__(self, dim: int = 256) -> None:
        """Настраивает запасной способ сравнения текстов."""
        self.dim = dim
        self.name = f"hashing-{dim}"

    def _tokens(self, text: str) -> Iterable[str]:
        """Разбивает текст на слова для поиска."""
        words = [word for word in text.lower().split() if word]
        for word in words:
            yield word
        for first, second in zip(words, words[1:], strict=False):
            yield f"{first} {second}"

    def _vector(self, text: str) -> list[float]:
        """Создаёт числовое описание текста по его словам."""
        vector = np.zeros(self.dim, dtype=np.float32)
        for token in self._tokens(text):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        return _l2_normalize(vector).tolist()

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        """Преобразует документы в числа запасным способом."""
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        """Преобразует запрос в числа запасным способом."""
        return self._vector(text)


def create_embedder(kind: str = "e5", *, model_name: str = "", dim: int = 0, **kwargs) -> Embedder:
    """Фабрика эмбеддера по настройке `RAG_EMBEDDER`."""
    if kind == "hashing":
        return HashingEmbedder(dim=dim or 256)
    return E5Embedder(
        model_name=model_name or "intfloat/multilingual-e5-large",
        dim=dim or 1024,
        **kwargs,
    )
