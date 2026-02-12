"""Flow: Fresh Products Discovery — znajduje niedawno opublikowane i aktywnie sprzedawane produkty.

Trzy strategie odkrywania:
1. Newest Arrivals — sort by date-desc-rank dla top keywords
2. Movers & Shakers — produkty z największym wzrostem BSR (24h)
3. Product Enrichment — Date First Available + seller + is_merch ze stron produktów

Sygnały świeżości:
- date_first_available < 30 dni → "nowy produkt"
- bought_past_month > 0 → "aktywnie sprzedawany"
- Movers & Shakers → "trending teraz"
- is_merch_by_amazon = true → "Merch competitor"
"""
import time
import logging
from datetime import date, timedelta
from typing import Optional
from prefect import flow, task, get_run_logger

from ..db import get_connection, upsert_products
from ..config import SEED_KEYWORDS, MARKETPLACES, PYINVOKE_API_URL, PYINVOKE_API_TOKEN
from ..openclaw_client import OpenClawClient, OpenClawError, CaptchaError
from ..models import Product
from ..tasks.orchestrator_utils import (
    orchestrator_lock, log_orchestrator_cycle, finish_orchestrator_cycle,
    interruptible_sleep,
)

logger = logging.getLogger(__name__)

WAIT_BETWEEN_REQUESTS = 15  # seconds between OpenClaw calls


# ── Tasks ─────────────────────────────────────────────────────

@task(name="discover-newest-arrivals", retries=1, retry_delay_seconds=30)
def discover_newest_arrivals(
    keywords: list[str],
    marketplace: str = "com",
    max_pages: int = 2,
) -> list[Product]:
    """Szukaj najnowszych produktów dla każdego keyword (sort=date-desc-rank)."""
    log = get_run_logger()
    client = OpenClawClient(api_url=PYINVOKE_API_URL, api_token=PYINVOKE_API_TOKEN)
    all_products = []

    for kw in keywords:
        log.info(f"🆕 Newest arrivals: '{kw}' @ {marketplace}")
        try:
            products = client.search_newest(kw, marketplace, max_pages)
            all_products.extend(products)
            log.info(f"  → {len(products)} products (newest)")
        except (OpenClawError, CaptchaError) as e:
            log.warning(f"  → Failed: {e}")
        time.sleep(WAIT_BETWEEN_REQUESTS)

    return all_products


@task(name="discover-movers-shakers", retries=1, retry_delay_seconds=30)
def discover_movers_shakers(marketplace: str = "com") -> list[Product]:
    """Scrape Movers & Shakers — trending produkty z ostatnich 24h."""
    log = get_run_logger()
    client = OpenClawClient(api_url=PYINVOKE_API_URL, api_token=PYINVOKE_API_TOKEN)

    log.info(f"📈 Movers & Shakers @ {marketplace}")
    products = client.scrape_movers_shakers(marketplace)
    log.info(f"  → {len(products)} trending products")
    return products


@task(name="enrich-product-details", retries=1, retry_delay_seconds=10)
def enrich_product_details(
    marketplace: str = "com",
    limit: int = 20,
    strategy: str = "missing_date",
) -> dict:
    """Enrichuj istniejące produkty o Date First Available, seller, brand.
    
    strategy:
    - "missing_date": produkty bez date_first_available
    - "bought_recently": produkty z bought_past_month > 0 (priorytet)
    - "newest_first_seen": ostatnio dodane do DB
    """
    log = get_run_logger()
    client = OpenClawClient(api_url=PYINVOKE_API_URL, api_token=PYINVOKE_API_TOKEN)

    with get_connection() as conn:
        cur = conn.cursor()
        if strategy == "bought_recently":
            cur.execute("""
                SELECT asin, marketplace FROM amazon_products
                WHERE marketplace = %s AND bought_past_month > 0
                AND date_first_available IS NULL
                ORDER BY bought_past_month DESC
                LIMIT %s
            """, (marketplace, limit))
        elif strategy == "newest_first_seen":
            cur.execute("""
                SELECT asin, marketplace FROM amazon_products
                WHERE marketplace = %s AND date_first_available IS NULL
                ORDER BY first_seen_at DESC
                LIMIT %s
            """, (marketplace, limit))
        else:  # missing_date
            cur.execute("""
                SELECT asin, marketplace FROM amazon_products
                WHERE marketplace = %s AND date_first_available IS NULL
                ORDER BY last_updated_at ASC
                LIMIT %s
            """, (marketplace, limit))
        targets = cur.fetchall()

    enriched = 0
    merch_count = 0

    for asin, mkt in targets:
        try:
            details = client.enrich_product_details(asin, mkt)
            if not details:
                continue

            with get_connection() as conn:
                cur = conn.cursor()
                updates = []
                params = []

                if details.get("date_first_available"):
                    updates.append("date_first_available = %s")
                    params.append(details["date_first_available"])
                if details.get("bsr"):
                    updates.append("bsr_overall = %s")
                    params.append(details["bsr"])
                if details.get("category"):
                    updates.append("bsr_category = %s")
                    params.append(details["category"])
                if details.get("seller"):
                    updates.append("seller = %s")
                    params.append(details["seller"])
                if details.get("brand"):
                    updates.append("brand = %s")
                    params.append(details["brand"])
                if details.get("is_merch"):
                    updates.append("is_merch_by_amazon = TRUE")
                    merch_count += 1

                if updates:
                    updates.append("last_updated_at = NOW()")
                    sql = f"UPDATE amazon_products SET {', '.join(updates)} WHERE asin = %s AND marketplace = %s"
                    params.extend([asin, mkt])
                    cur.execute(sql, params)
                    enriched += 1

            log.info(f"  ✅ {asin}: date={details.get('date_first_available')}, "
                     f"seller={details.get('seller','?')[:20]}, merch={details.get('is_merch')}")
        except Exception as e:
            log.warning(f"  ❌ {asin}: {e}")
        time.sleep(4)  # Be gentle

    stats = {"enriched": enriched, "merch_detected": merch_count, "total_targets": len(targets)}
    log.info(f"Enrichment done: {enriched}/{len(targets)} products, {merch_count} Merch detected")
    return stats


@task(name="find-hot-fresh-products")
def find_hot_fresh_products(days: int = 30, min_bought: int = 50) -> list[dict]:
    """Zapytaj DB o produkty które są świeże I sprzedawane."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT asin, marketplace, title, price, bsr_overall,
                   date_first_available, bought_past_month, is_merch_by_amazon,
                   seller, brand, discovery_source, rating, review_count
            FROM amazon_products
            WHERE (
                -- Niedawno opublikowane (z enrichment)
                (date_first_available > NOW() - INTERVAL '%s days')
                OR
                -- Aktywnie sprzedawane
                (bought_past_month >= %s)
                OR
                -- Trending / nowe (z badge lub sort)
                (discovery_source IN ('movers_shakers', 'new_on_amazon', 'newest'))
            )
            ORDER BY 
                COALESCE(bought_past_month, 0) DESC,
                date_first_available DESC NULLS LAST,
                first_seen_at DESC
            LIMIT 100
        """, (days, min_bought))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


# ── Main Flow ─────────────────────────────────────────────────

@flow(name="fresh-products-discovery", log_prints=True)
def fresh_products_discovery(
    marketplace: str = "com",
    top_keywords: int = 5,
    newest_pages: int = 2,
    enrich_limit: int = 15,
):
    """Odkryj niedawno opublikowane i aktywnie sprzedawane produkty.
    
    Pipeline:
    1. Newest Arrivals — top N keywords, sort by date
    2. Movers & Shakers — trending w fashion
    3. Sync do DB
    4. Enrich detale (Date First Available, seller, Merch detection)
    5. Raport "hot & fresh" products
    """
    print(f"🔥 Fresh Products Discovery — {marketplace}")

    # Wybierz top keywords (z DB lub seed)
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT keyword FROM keyword_competition
            WHERE marketplace = %s AND total_results > 0
            ORDER BY opportunity_score DESC
            LIMIT %s
        """, (marketplace, top_keywords))
        keywords = [r[0] for r in cur.fetchall()]

    if not keywords:
        keywords = list(SEED_KEYWORDS.get(marketplace, SEED_KEYWORDS["com"]))[:top_keywords]
    print(f"📋 Keywords: {keywords}")

    # ── Step 1: Newest Arrivals ──
    print(f"\n{'─'*40}")
    print("🆕 STEP 1: Newest Arrivals")
    newest = discover_newest_arrivals(keywords, marketplace, newest_pages)
    print(f"  → {len(newest)} najnowszych produktów")

    # ── Step 2: Movers & Shakers ──
    print(f"\n{'─'*40}")
    print("📈 STEP 2: Movers & Shakers")
    movers = discover_movers_shakers(marketplace)
    print(f"  → {len(movers)} trending produktów")

    # ── Step 3: Sync to DB ──
    all_products = newest + movers
    if all_products:
        stats = upsert_products(all_products)
        print(f"\n💾 DB sync: {stats['inserted']} nowych, {stats['updated']} zaktualizowanych")
    else:
        stats = {"inserted": 0, "updated": 0}
        print("⚠️ Brak produktów do zapisania")

    # ── Step 4: Enrich missing details ──
    print(f"\n{'─'*40}")
    print("🔍 STEP 3: Enrichment (Date First Available, Seller, Merch)")

    # Priorytet: produkty z bought_past_month > 0 (aktywnie sprzedawane)
    enrich_stats = enrich_product_details(marketplace, enrich_limit, strategy="bought_recently")
    if enrich_stats["total_targets"] == 0:
        # Fallback: najnowsze w DB
        enrich_stats = enrich_product_details(marketplace, enrich_limit, strategy="newest_first_seen")
    print(f"  → {enrich_stats['enriched']} wzbogaconych, {enrich_stats['merch_detected']} Merch")

    # ── Step 5: Hot & Fresh raport ──
    print(f"\n{'─'*40}")
    print("🔥 STEP 4: Hot & Fresh Products")
    hot = find_hot_fresh_products(days=30, min_bought=50)

    # Podsumowanie
    with_bought = [p for p in hot if p.get("bought_past_month") and p["bought_past_month"] > 0]
    with_date = [p for p in hot if p.get("date_first_available")]
    merch = [p for p in hot if p.get("is_merch_by_amazon")]

    print(f"  📊 HOT products: {len(hot)}")
    print(f"  🛒 Z bought_past_month: {len(with_bought)}")
    print(f"  📅 Z date_first_available: {len(with_date)}")
    print(f"  👕 Merch by Amazon: {len(merch)}")

    # Top 10
    if hot:
        print(f"\n  {'─'*50}")
        print(f"  TOP 10 HOT & FRESH:")
        for i, p in enumerate(hot[:10], 1):
            bought = f"🛒{p['bought_past_month']}+" if p.get("bought_past_month") else ""
            dfa = f"📅{p['date_first_available']}" if p.get("date_first_available") else ""
            bsr = f"BSR#{p['bsr_overall']}" if p.get("bsr_overall") else ""
            merch_flag = "👕" if p.get("is_merch_by_amazon") else ""
            print(f"  {i:2d}. [{p['asin']}] ${p.get('price','?')} {bsr} {bought} {dfa} {merch_flag}")
            print(f"      {p['title'][:70]}")

    return {
        "newest_found": len(newest),
        "movers_found": len(movers),
        "db_inserted": stats["inserted"],
        "db_updated": stats["updated"],
        "enriched": enrich_stats["enriched"],
        "merch_detected": enrich_stats["merch_detected"],
        "hot_products": len(hot),
    }


if __name__ == "__main__":
    fresh_products_discovery(marketplace="com", top_keywords=3, enrich_limit=5)
