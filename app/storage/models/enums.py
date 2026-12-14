"""Содержит списки допустимых значений для данных приложения."""

from enum import StrEnum


class SourceType(StrEnum):
    """Откуда приходят данные."""

    OWN_STORE = "own_store"
    COMPETITOR_WEBSITE = "competitor_website"
    YOUTUBE_CHANNEL = "youtube_channel"
    TELEGRAM_CHANNEL = "telegram_channel"
    MARKETPLACE_ACCOUNT = "marketplace_account"
    LICENSED_DATA_PROVIDER = "licensed_data_provider"


class AccessMode(StrEnum):
    """На каком основании данные разрешено забирать."""

    PUBLIC = "public"
    OFFICIAL_API = "official_api"
    LICENSED_PROVIDER = "licensed_provider"
    MANUAL_FIXTURE = "manual_fixture"


class SourceStatus(StrEnum):
    """Жизненный цикл источника."""

    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


class RobotsStatus(StrEnum):
    """Что сказал robots.txt про обход сайта."""

    UNKNOWN = "unknown"
    ALLOWED = "allowed"
    PARTIALLY_ALLOWED = "partially_allowed"
    DISALLOWED = "disallowed"


class TermsReviewStatus(StrEnum):
    """Проверены ли условия использования источника человеком."""

    NOT_REVIEWED = "not_reviewed"
    REVIEWED_ALLOWED = "reviewed_allowed"
    REVIEWED_RESTRICTED = "reviewed_restricted"


class CrawlJobType(StrEnum):
    """Зачем запускали обход."""

    DISCOVERY = "discovery"
    FULL_CRAWL = "full_crawl"
    INCREMENTAL_CRAWL = "incremental_crawl"
    SINGLE_PAGE_REFRESH = "single_page_refresh"


class CrawlJobStatus(StrEnum):
    """Жизненный цикл задачи обхода: pending → running → completed / failed / cancelled."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ExtractionMethod(StrEnum):
    """Каким способом из карточки достали данные."""

    JSON_LD = "json_ld"
    MICRODATA = "microdata"
    HTML = "html"
    MANUAL = "manual"


class PriceType(StrEnum):
    """Что за цена: обычная, акционная, «от…» или неизвестно."""

    REGULAR = "regular"
    SALE = "sale"
    FROM = "from"
    UNKNOWN = "unknown"


class AvailabilityStatus(StrEnum):
    """Наличие товара."""

    IN_STOCK = "in_stock"
    OUT_OF_STOCK = "out_of_stock"
    PREORDER = "preorder"
    MADE_TO_ORDER = "made_to_order"
    UNKNOWN = "unknown"


class MatchType(StrEnum):
    """Каким правилом каскада пара признана совпадением."""

    EXACT_GTIN = "exact_gtin"
    EXACT_MPN_BRAND = "exact_mpn_brand"
    BRAND_MODEL = "brand_model"
    ATTRIBUTE_SIMILARITY = "attribute_similarity"
    MANUAL = "manual"


class MatchRelation(StrEnum):
    """Насколько сильно совпадают товары. В Price Index идут только exact и comparable."""

    EXACT = "exact"
    COMPARABLE = "comparable"
    SIMILAR = "similar"
    DIFFERENT = "different"


class MatchStatus(StrEnum):
    """Решение по паре: подсказана, подтверждена человеком или отклонена."""

    SUGGESTED = "suggested"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class CategoryMappingMethod(StrEnum):
    """Как сырая категория сайта попала в таксономию."""

    RULE = "rule"
    LLM_SUGGESTED = "llm_suggested"
    MANUAL = "manual"


class ReviewAspect(StrEnum):
    """Аспект отзыва для демо-категории."""

    LEATHER_QUALITY = "leather_quality"
    EMBOSSING_QUALITY = "embossing_quality"
    PRODUCTION_TIME = "production_time"
    MATCHES_LAYOUT = "matches_layout"
    PACKAGING = "packaging"
    COMMUNICATION = "communication"
    DELIVERY = "delivery"
    PRICE = "price"


class ReviewSentiment(StrEnum):
    """Тональность высказывания об аспекте."""

    POSITIVE = "positive"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"


class InsightType(StrEnum):
    """Что это: проблема, преимущество или простое упоминание."""

    PROBLEM = "problem"
    STRENGTH = "strength"
    MENTION = "mention"


class ExtractionSource(StrEnum):
    """Чем получен аспект: правилом или моделью."""

    RULE = "rule"
    LLM = "llm"


class BusinessArea(StrEnum):
    """Область бизнеса, к которой относится рекомендация."""

    PRICING = "pricing"
    ASSORTMENT = "assortment"
    PRODUCT_CONTENT = "product_content"
    MARKETING = "marketing"
    CUSTOMER_EXPERIENCE = "customer_experience"


class RecommendationStatus(StrEnum):
    """Жизненный цикл рекомендации: черновик → проверено → решение человека."""

    DRAFT = "draft"
    REVIEWED = "reviewed"
    APPROVED = "approved"
    REJECTED = "rejected"


class ReviewStatus(StrEnum):
    """Хранит состояние проверки рекомендации пользователем."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class RunStatus(StrEnum):
    """Чем закончился прогон исследования."""

    RUNNING = "running"
    COMPLETED = "completed"
    INSUFFICIENT_DATA = "insufficient_data"
    FAILED = "failed"
