"""Загружает настройки приложения из переменных среды и файла .env."""

from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Конфигурация AI Market Radar."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["local", "test", "prod"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    database_url: str = "postgresql+psycopg://radar:radar@localhost:5433/radar"

    demo_sites_base_url: str = "http://localhost:8081"
    demo_allowed_hosts: str = ""

    crawl_user_agent: str = "AI-Market-RadarBot/0.1"
    crawl_max_pages: int = Field(default=200, ge=1, le=10_000)
    crawl_max_depth: int = Field(default=2, ge=0, le=10)
    crawl_max_sitemaps: int = Field(default=10, ge=1, le=100)
    crawl_max_sitemap_urls: int = Field(default=5000, ge=1, le=100_000)
    crawl_max_response_bytes: int = Field(default=2_000_000, ge=1024, le=100_000_000)
    crawl_timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    crawl_delay_seconds: float = Field(default=0.0, ge=0, le=10)
    crawl_max_redirects: int = Field(default=3, ge=0, le=10)
    
    crawl_retries: int = Field(default=2, ge=0, le=5)
    crawl_backoff_seconds: float = Field(default=0.5, ge=0, le=30)

    price_ttl_days: int = 7
    min_competitor_offers: int = 1

    llm_api_key: str | None = None
    llm_base_url: str = "https://llm.api.cloud.yandex.net/v1"
    llm_model: str = "yandexgpt-lite"
    llm_timeout_seconds: float = 30.0
    llm_verify_ssl: bool = True
    llm_ca_bundle: str | None = None
    llm_extra_body: dict[str, Any] = Field(default_factory=dict)

    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None
    qdrant_collection: str = "radar_chunks"
    
    rag_embedding_model: str = "intfloat/multilingual-e5-large"
    rag_embedding_dim: int = 1024
    
    rag_embedder: Literal["e5", "hashing"] = "e5"
    fastembed_cache_path: str | None = None
    rag_batch_size: int = Field(default=32, ge=1, le=256)
    rag_default_k: int = Field(default=10, ge=1, le=100)
    rag_dense_k: int = Field(default=50, ge=1, le=500)
    rag_lexical_k: int = Field(default=50, ge=1, le=500)
    
    rag_rrf_k: int = Field(default=60, ge=1, le=200)
    
    rag_template_df_threshold: float = Field(default=0.12, ge=0.0, le=1.0)
    rag_enable_rerank: bool = False
    rag_rerank_model: str = "BAAI/bge-reranker-v2-m3-int8"
    rag_rerank_candidates: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def _forbid_demo_hosts_in_prod(self) -> "Settings":
        """Запрещает использовать адреса демонстрационных сайтов в рабочем режиме."""
        if self.app_env == "prod" and self.demo_allowed_hosts.strip():
            raise ValueError(
                "APP_ENV=prod не допускает DEMO_ALLOWED_HOSTS: "
                "в строгом режиме приватные адреса запрещены без исключений"
            )
        return self

    @computed_field
    @property
    def demo_hosts(self) -> frozenset[str]:
        """Возвращает список демонстрационных сайтов, доступных в локальном режиме."""
        return frozenset(
            host.strip().lower() for host in self.demo_allowed_hosts.split(",") if host.strip()
        )

    @computed_field
    @property
    def strict_network(self) -> bool:
        """Проверяет, включены ли строгие ограничения для сетевых адресов."""
        return self.app_env == "prod"

    @computed_field
    @property
    def langfuse_enabled(self) -> bool:
        """Проверяет, настроена ли запись хода анализа."""
        return bool(self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_settings() -> Settings:
    """Возвращает единственный экземпляр настроек на процесс."""
    return Settings()
