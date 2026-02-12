"""Prefect tasks: Competition Analyzer."""
import logging
from prefect import task

from ..models import KeywordCompetition
from ..openclaw_client import OpenClawClient, OpenClawError

logger = logging.getLogger(__name__)


def calculate_opportunity(total_results: int, avg_bsr: int, avg_reviews: int) -> float:
    """Oblicz opportunity score 0.0 - 1.0.
    
    Wysoki score = mało konkurencji, dobra sprzedaż, łatwe wejście.
    """
    comp = max(0.0, 1.0 - total_results / 50000)
    bsr = max(0.0, 1.0 - avg_bsr / 500000) if avg_bsr else 0.5
    barrier = max(0.0, 1.0 - avg_reviews / 300) if avg_reviews else 0.5
    return round(comp * 0.4 + bsr * 0.3 + barrier * 0.3, 3)


@task(name="analyze-keyword-competition", retries=1, retry_delay_seconds=10)
def analyze_keyword_competition(
    keyword: str,
    marketplace: str = "com",
    products: list[dict] = None,
) -> KeywordCompetition:
    """Analiza konkurencji dla keyword.
    
    Jeśli products podane — liczy z nich.
    Jeśli nie — scrape page 1 przez OpenClaw.
    """
    if products is None:
        try:
            client = OpenClawClient()
            from .search_scraper import scrape_search_results
            raw = scrape_search_results.fn(keyword, marketplace, source="openclaw", max_pages=1)
            products = [p.model_dump() for p in raw]
        except Exception as e:
            logger.warning(f"Cannot scrape for competition: {e}")
            products = []

    total_results = 0
    if products:
        try:
            client = OpenClawClient()
            total_results = client.get_competition_count(keyword, marketplace)
        except Exception:
            pass

    bsr_values = [p.get("bsr_overall") or p.get("bsr") for p in products if (p.get("bsr_overall") or p.get("bsr"))]
    review_values = [p.get("review_count") or p.get("reviews") for p in products if (p.get("review_count") or p.get("reviews"))]

    avg_bsr = int(sum(bsr_values) / len(bsr_values)) if bsr_values else None
    min_bsr = min(bsr_values) if bsr_values else None
    avg_reviews = int(sum(review_values) / len(review_values)) if review_values else None

    score = calculate_opportunity(
        total_results,
        avg_bsr or 250000,
        avg_reviews or 150,
    )

    source_asins = [p.get("asin", "") for p in products[:20]]

    return KeywordCompetition(
        keyword=keyword,
        marketplace=marketplace,
        total_results=total_results,
        page1_avg_bsr=avg_bsr,
        page1_min_bsr=min_bsr,
        page1_avg_reviews=avg_reviews,
        opportunity_score=score,
        source_asins=source_asins,
    )
