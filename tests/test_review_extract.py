"""Извлечение отзывов со страницы: три способа разметки и HTML-фолбэк."""

from app.crawling.extractors.reviews import extract_reviews

JSON_LD_PAGE = """
<html><body>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Product",
  "name": "Фотоальбом А4",
  "review": [
    {
      "@type": "Review",
      "identifier": "rv-0001",
      "reviewBody": "Кожа плотная, тиснение чёткое.",
      "datePublished": "2026-05-14",
      "reviewRating": {"@type": "Rating", "ratingValue": 5},
      "url": "http://shop/catalog/album.html#review-rv-0001"
    },
    {
      "@type": "Review",
      "reviewBody": "Задержали изготовление на две недели.",
      "datePublished": "2026-06-02",
      "reviewRating": {"@type": "Rating", "ratingValue": 2}
    }
  ]
}
</script>
</body></html>
"""

MICRODATA_PAGE = """
<html><body>
<div itemscope itemtype="https://schema.org/Product">
  <span itemprop="name">Фотоальбом</span>
  <div itemprop="review" itemscope itemtype="https://schema.org/Review" id="review-rv-0007">
    <div itemprop="reviewRating" itemscope itemtype="https://schema.org/Rating">
      <meta itemprop="ratingValue" content="4">
    </div>
    <meta itemprop="datePublished" content="2026-05-20">
    <p itemprop="reviewBody">Упаковка отличная, коробка плотная.</p>
  </div>
</div>
</body></html>
"""

HTML_PAGE = """
<html><body>
<section class="reviews">
  <article class="review" id="review-rv-0042">
    <p class="review-meta">Оценка: 3 из 5 · 2026-07-01</p>
    <p class="review-text">Курьер привёз позже срока, ждали весь день.</p>
  </article>
</section>
</body></html>
"""

NO_DATES_PAGE = """
<html><body>
<div itemscope itemtype="https://schema.org/Review">
  <p itemprop="reviewBody">Отзыв без даты.</p>
</div>
</body></html>
"""


def test_json_ld_reviews_are_extracted() -> None:
    """Review из JSON-LD: текст, дата, оценка и адрес с якорем."""
    reviews = extract_reviews(JSON_LD_PAGE, "http://shop/catalog/album.html")

    assert len(reviews) == 2
    first = reviews[0]
    assert first.external_review_id == "rv-0001"
    assert first.rating == 5
    assert first.review_date.isoformat() == "2026-05-14"
    assert first.source_url.endswith("#review-rv-0001")
    assert first.method == "json_ld"


def test_review_without_own_url_gets_page_anchor() -> None:
    """Если url у отзыва нет, ссылка на источник — страница плюс якорь, а не просто страница."""
    reviews = extract_reviews(JSON_LD_PAGE, "http://shop/catalog/album.html")

    second = reviews[1]
    assert second.source_url.startswith("http://shop/catalog/album.html#review-")
    # Детерминированный id из текста: тот же отзыв при повторном сборе опознаётся.
    assert second.external_review_id.startswith("h-")


def test_microdata_review_is_extracted() -> None:
    """Microdata Review читается тем же кодом, что карточки: узлы приводятся к JSON-LD."""
    reviews = extract_reviews(MICRODATA_PAGE, "http://shop/catalog/album.html")

    assert len(reviews) == 1
    review = reviews[0]
    assert review.external_review_id == "rv-0007"
    assert review.rating == 4
    assert review.method == "microdata"
    assert review.review_date.isoformat() == "2026-05-20"


def test_html_fallback_reads_visible_block() -> None:
    """Без разметки отзыв берётся из видимого блока: дата и оценка — из плашки."""
    reviews = extract_reviews(HTML_PAGE, "http://shop/catalog/album.html")

    assert len(reviews) == 1
    review = reviews[0]
    assert review.external_review_id == "rv-0042"
    assert review.rating == 3
    assert review.review_date.isoformat() == "2026-07-01"
    assert review.method == "html"


def test_review_without_date_is_not_returned() -> None:
    """Отзыв без даты не доказательство: извлечение его отбрасывает."""
    assert extract_reviews(NO_DATES_PAGE, "http://shop/catalog/a.html") == []


def test_page_without_reviews_gives_empty_list() -> None:
    """Обычная карточка без отзывов — пустой список, а не исключение."""
    assert extract_reviews("<html><body><h1>Товар</h1></body></html>", "http://a/b") == []


def test_markup_and_visible_block_are_not_doubled() -> None:
    """Один и тот же отзыв не считается дважды: разметка и видимый блок дедуплицируются."""
    page = """
    <html><body>
    <script type="application/ld+json">
    {"@type": "Review", "reviewBody": "Кожа мягкая, швы аккуратные.",
     "datePublished": "2026-05-01", "ratingValue": 4,
     "url": "http://shop/a.html#review-rv-0009"}
    </script>
    <article class="review" id="review-rv-0009">
      <p class="review-meta">Оценка: 4 из 5 · 2026-05-01</p>
      <p class="review-text">Кожа мягкая, швы аккуратные.</p>
    </article>
    </body></html>
    """

    reviews = extract_reviews(page, "http://shop/a.html")

    assert len(reviews) == 1
    assert reviews[0].method == "json_ld"
