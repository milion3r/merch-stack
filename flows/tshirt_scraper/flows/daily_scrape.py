"""Flow: Daily Scrape — scraping + competition + BSR + niche scores."""
import time
import logging
from datetime import datetime
from prefect import flow

from ..config import SEED_KEYWORDS, RATE_LIMITS, MARKETPLACES
from ..models import Product
from ..db import log_scrape_run, finish_scrape_run, get_product_count
from ..tasks.search_scraper import scrape_search_results
from ..tasks.competition_analyzer import analyze_keyword_competition
from ..tasks.bsr_tracker import snapshot_daily_bsr
from ..tasks.db_sync import sync_products, sync_keyword_competition, calculate_niche_scores

logger = logging.getLogger(__name__)


@flow(name="tshirt-daily-scrape", log_prints=True)
def daily_scrape_flow(
    marketplaces: list[str] = None,
    max_keywords_per_marketplace: int = 20,
    max_pages_per_keyword: int = 3,
    run_competition: bool = True,
    run_bsr: bool = True,
):
    """Codzienny flow scrapowania T-shirtow Amazon.
    
    1. Scrape search results per keyword per marketplace
    2. Upsert products do DB
    3. Analiza konkurencji per keyword
    4. BSR daily snapshot
    5. Niche scores
    """
    if marketplaces is None:
        marketplaces = ["com", "co.uk"]

    start = time.time()
    total_products = 0
    total_with_bsr = 0

    for mp in marketplaces:
        run_id = log_scrape_run(
            "daily_scrape",
            marketplace=mp,
            keywords_count=min(len(SEED_KEYWORDS.get(mp, [])), max_keywords_per_marketplace),
            source="auto",
        )

        mp_products = 0
        mp_bsr = 0
        keywords = SEED_KEYWORDS.get(mp, [])[:max_keywords_per_marketplace]

        print(f"\n{'='*60}")
        print(f"Marketplace: amazon.{mp} | {len(keywords)} keywords | max {max_pages_per_keyword} pages")
        print(f"{'='*60}")

        for i, keyword in enumerate(keywords):
            print(f"\n[{i+1}/{len(keywords)}] '{keyword}'")

            try:
                products = scrape_search_results(
                    keyword=keyword,
                    marketplace=mp,
                    source="auto",
                    max_pages=max_pages_per_keyword,
                )

                if products:
                    result = sync_products(products)
                    with_bsr = sum(1 for p in products if p.bsr_overall)
                    mp_products += len(products)
                    mp_bsr += with_bsr
                    print(f"   {len(products)} products ({result['inserted']} new, {result['updated']} updated, {with_bsr} BSR)")

                    if run_competition:
                        kc = analyze_keyword_competition(
                            keyword=keyword,
                            marketplace=mp,
                            products=[p.model_dump() for p in products],
                        )
                        sync_keyword_competition(kc)
                        print(f"   Competition: {kc.total_results} results, score={kc.opportunity_score}")
                else:
                    print(f"   0 products")

            except Exception as e:
                print(f"   Error: {e}")
                logger.error(f"Keyword '{keyword}' failed: {e}", exc_info=True)

            if i < len(keywords) - 1:
                delay = RATE_LIMITS["openclaw"]["keyword_delay"]
                print(f"   Waiting {delay}s...")
                time.sleep(delay)

        total_products += mp_products
        total_with_bsr += mp_bsr

        if run_bsr and mp_products > 0:
            print(f"\nBSR snapshot for {mp}...")
            bsr_count = snapshot_daily_bsr(marketplace=mp, limit=50)
            print(f"   BSR: {bsr_count} snapshots saved")

        print(f"\nCalculating niche scores for {mp}...")
        niche_count = calculate_niche_scores(marketplace=mp)
        print(f"   Niches: {niche_count}")

        duration = int(time.time() - start)
        finish_scrape_run(
            run_id,
            products_found=mp_products,
            products_with_bsr=mp_bsr,
            duration_seconds=duration,
            status="completed",
        )

    duration = int(time.time() - start)
    db_total = get_product_count()

    print(f"\n{'='*60}")
    print(f"DONE | {total_products} products | {total_with_bsr} BSR | {duration}s | DB total: {db_total}")
    print(f"{'='*60}")

    return {
        "total_products": total_products,
        "total_with_bsr": total_with_bsr,
        "duration_seconds": duration,
        "db_total": db_total,
    }


if __name__ == "__main__":
    daily_scrape_flow(
        marketplaces=["com"],
        max_keywords_per_marketplace=2,
        max_pages_per_keyword=1,
        run_competition=True,
        run_bsr=False,
    )
