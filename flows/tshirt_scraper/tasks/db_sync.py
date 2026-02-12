"""Prefect tasks: DB Sync (PostgreSQL)."""
import time
import logging
from prefect import task

from ..models import Product, KeywordCompetition, NicheScore
from ..db import (
    upsert_products,
    upsert_keyword_competition,
    upsert_niche_score,
    log_scrape_run,
    finish_scrape_run,
    get_connection,
)

logger = logging.getLogger(__name__)


@task(name="sync-products-to-db")
def sync_products(products: list[Product]) -> dict:
    """Zapisz produkty do PostgreSQL."""
    if not products:
        return {"inserted": 0, "updated": 0}

    result = upsert_products(products)
    logger.info(f"DB sync: {result['inserted']} inserted, {result['updated']} updated")
    return result


@task(name="sync-keyword-competition")
def sync_keyword_competition(kc: KeywordCompetition) -> None:
    """Zapisz analizę konkurencji."""
    upsert_keyword_competition(kc)
    logger.info(f"Competition saved: {kc.keyword}@{kc.marketplace} score={kc.opportunity_score}")


@task(name="calculate-niche-scores")
def calculate_niche_scores(marketplace: str = "com") -> int:
    """Przelicz oceny nisz na podstawie danych w DB."""
    with get_connection() as conn:
        cur = conn.cursor()
        # Grupuj produkty po pierwszym keyword
        cur.execute("""
            SELECT 
                keywords->0 as niche,
                COUNT(*) as cnt,
                AVG(bsr_overall)::int as avg_bsr,
                AVG(review_count)::int as avg_reviews
            FROM amazon_products
            WHERE marketplace = %s AND keywords != '[]'::jsonb
            GROUP BY keywords->0
            HAVING COUNT(*) >= 3
            ORDER BY COUNT(*) DESC
        """, (marketplace,))
        rows = cur.fetchall()

    saved = 0
    for niche_raw, cnt, avg_bsr, avg_reviews in rows:
        niche = str(niche_raw).strip('"') if niche_raw else "unknown"
        if not niche or niche == "null":
            continue

        saturation = min(1.0, cnt / 100)
        opp_bsr = max(0.0, 1.0 - (avg_bsr or 250000) / 500000)
        opp_reviews = max(0.0, 1.0 - (avg_reviews or 100) / 300)
        opportunity = round((1 - saturation) * 0.4 + opp_bsr * 0.3 + opp_reviews * 0.3, 2)

        ns = NicheScore(
            niche=niche,
            marketplace=marketplace,
            avg_bsr=avg_bsr,
            product_count=cnt,
            saturation=round(saturation, 2),
            opportunity=opportunity,
        )
        upsert_niche_score(ns)
        saved += 1

    logger.info(f"Niche scores: {saved} niches for {marketplace}")
    return saved
