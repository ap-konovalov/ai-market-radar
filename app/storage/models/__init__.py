"""Загружает описания всех таблиц базы данных."""

from app.storage.models.agents import AnalysisRun, RecommendationRecord
from app.storage.models.catalog import (
    Category,
    CategoryMapping,
    OfferSnapshot,
    Product,
    ProductListing,
    ProductMatch,
)
from app.storage.models.enums import (
    CategoryMappingMethod,
    MatchRelation,
    MatchStatus,
    MatchType,
)
from app.storage.models.project import BusinessProfile, Project
from app.storage.models.reviews import Review, ReviewInsight
from app.storage.models.source import CrawlJob, RawPage, Source

__all__ = [
    "AnalysisRun",
    "BusinessProfile",
    "Category",
    "CategoryMapping",
    "CategoryMappingMethod",
    "CrawlJob",
    "MatchRelation",
    "MatchStatus",
    "MatchType",
    "OfferSnapshot",
    "Product",
    "ProductListing",
    "ProductMatch",
    "RawPage",
    "RecommendationRecord",
    "Review",
    "ReviewInsight",
    "Source",
    "Project",
]
