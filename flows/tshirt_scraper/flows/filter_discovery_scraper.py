"""Flow: Systematic Filter Discovery Scraper — Amazon graphic t-shirt.

Strategia:
1. Nawiguj do Amazon search "graphic t shirt" + Newest Arrivals + Seller Amazon.com
2. Dynamicznie odkryj WSZYSTKIE filtry z sidebara (Themes, Neck Style, Pattern, etc.)
3. Dla każdego filtra: nawiguj → scrape produkty → zapisz do DB
4. Deduplikuj i oznacz produkty discovery_source = "filter:{section}/{name}"

Każdy filtr daje ~48-96 produktów (1-2 strony), razem 1000-3000+ unikalnych produktów.
"""
import time
import logging
from datetime import date
from typing import Optional
from prefect import flow, task, get_run_logger

from ..db import get_connection, upsert_products, log_scrape_run, finish_scrape_run
from ..config import (
    PYINVOKE_API_URL, PYINVOKE_API_TOKEN,
    FILTER_SECTIONS_PRIORITY, AMAZON_SELLER_IDS,
)
from ..openclaw_client import OpenClawClient, OpenClawError, CaptchaError
from ..models import Product

logger = logging.getLogger(__name__)

WAIT_BETWEEN_FILTERS = 10  # seconds between filter scrapes


# ── Tasks ─────────────────────────────────────────────────────

@task(name="discover-sidebar-filters", retries=1, retry_delay_seconds=30)
def discover_sidebar_filters(
    keyword: str = "graphic t shirt",
    marketplace: str = "com",
    sort_newest: bool = True,
    seller_amazon: bool = True,
    sections: list[str] = None,
) -> dict[str, list[dict]]:
    """Nawiguj do Amazon search i wyciągnij wszystkie dostępne filtry z sidebara.
    
    Returns dict: {section_name: [{name, url}, ...]}
    """
    log = get_run_logger()
    client = OpenClawClient(api_url=PYINVOKE_API_URL, api_token=PYINVOKE_API_TOKEN)

    log.info(f"🔍 Discovering filters: '{keyword}' @ {marketplace}")
    log.info(f"   sort_newest={sort_newest}, seller_amazon={seller_amazon}")

    raw_filters = client.discover_filters(
        keyword, marketplace, sort_newest, seller_amazon,
    )

    # Group by section
    by_section: dict[str, list[dict]] = {}
    for f in raw_filters:
        sec = f.get("section", "Unknown")
        by_section.setdefault(sec, []).append({
            "name": f["name"],
            "url": f["url"],
        })

    # Filter to requested sections (or all)
    if sections:
        # Fuzzy match: "Themes" matches "Themes", "Theme" etc.
        filtered = {}
        for wanted in sections:
            wl = wanted.lower().strip()
            for sec, items in by_section.items():
                if wl in sec.lower() or sec.lower() in wl:
                    filtered[sec] = items
                    break
        by_section = filtered

    # Report
    log.info(f"\n📋 Odkryte sekcje filtrów:")
    for sec, items in by_section.items():
        names = [f["name"] for f in items[:5]]
        more = f" (+{len(items)-5} more)" if len(items) > 5 else ""
        log.info(f"  {sec}: {', '.join(names)}{more}")

    total = sum(len(v) for v in by_section.values())
    log.info(f"\n  TOTAL: {total} filtrów w {len(by_section)} sekcjach")
    return by_section


@task(name="scrape-single-filter", retries=1, retry_delay_seconds=20)
def scrape_single_filter(
    filter_url: str,
    filter_name: str,
    filter_section: str,
    marketplace: str = "com",
    max_pages: int = 2,
) -> list[Product]:
    """Scrape produkty z jednego filtra Amazon."""
    log = get_run_logger()
    client = OpenClawClient(api_url=PYINVOKE_API_URL, api_token=PYINVOKE_API_TOKEN)

    log.info(f"🏷️ Scraping filter: [{filter_section}] {filter_name}")
    products = client.scrape_filter_url(
        filter_url, marketplace, max_pages,
        filter_name=filter_name, filter_section=filter_section,
    )
    log.info(f"  → {len(products)} products")
    return products


@task(name="batch-sync-to-db")
def batch_sync_to_db(all_products: list[Product]) -> dict:
    """Deduplikuj i zapisz wszystkie produkty do DB."""
    log = get_run_logger()
    if not all_products:
        return {"inserted": 0, "updated": 0, "unique": 0}

    # Global dedup by ASIN
    seen = set()
    unique = []
    for p in all_products:
        if p.asin not in seen:
            seen.add(p.asin)
            unique.append(p)

    stats = upsert_products(unique)
    stats["unique"] = len(unique)
    log.info(f"💾 DB: {stats['inserted']} nowych, {stats['updated']} updated, {len(unique)} unikalnych")
    return stats


@task(name="filter-scrape-report")
def filter_scrape_report(
    filters_by_section: dict,
    products_by_filter: dict[str, int],
    db_stats: dict,
) -> dict:
    """Generuj raport z systematycznego scrapingu filtrów."""
    log = get_run_logger()

    total_filters = sum(len(v) for v in filters_by_section.values())
    total_products = sum(products_by_filter.values())
    filters_with_products = sum(1 for v in products_by_filter.values() if v > 0)

    log.info(f"\n{'═'*60}")
    log.info(f"📊 RAPORT FILTER DISCOVERY SCRAPER")
    log.info(f"{'═'*60}")
    log.info(f"  Filtry odkryte:       {total_filters}")
    log.info(f"  Filtry zescrapowane:  {len(products_by_filter)}")
    log.info(f"  Filtry z produktami:  {filters_with_products}")
    log.info(f"  Produkty znalezione:  {total_products}")
    log.info(f"  Unikalne (DB):        {db_stats.get('unique', '?')}")
    log.info(f"  Nowe w DB:            {db_stats.get('inserted', 0)}")
    log.info(f"  Zaktualizowane:       {db_stats.get('updated', 0)}")

    # Top filters by product count
    log.info(f"\n  🏆 TOP 10 filtrów (wg liczby produktów):")
    sorted_filters = sorted(products_by_filter.items(), key=lambda x: x[1], reverse=True)
    for i, (name, count) in enumerate(sorted_filters[:10], 1):
        log.info(f"  {i:2d}. {name}: {count} produktów")

    # DB stats
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM amazon_products")
        total_db = cur.fetchone()[0]
        cur.execute("""
            SELECT COUNT(*) FROM amazon_products
            WHERE discovery_source LIKE 'filter:%'
        """)
        filter_products = cur.fetchone()[0]
        cur.execute("""
            SELECT COUNT(DISTINCT discovery_source) FROM amazon_products
            WHERE discovery_source LIKE 'filter:%'
        """)
        unique_filters = cur.fetchone()[0]

    log.info(f"\n  💾 DB TOTAL: {total_db} produktów")
    log.info(f"  💾 Z filtrów: {filter_products} ({unique_filters} unikalnych filtrów)")

    return {
        "total_filters_discovered": total_filters,
        "filters_scraped": len(products_by_filter),
        "total_products_found": total_products,
        "unique_products": db_stats.get("unique", 0),
        "db_inserted": db_stats.get("inserted", 0),
        "db_updated": db_stats.get("updated", 0),
        "total_db": total_db,
    }


# ── Main Flow ─────────────────────────────────────────────────

@flow(name="systematic-filter-scraper", log_prints=True)
def systematic_filter_scraper(
    keyword: str = "graphic t shirt",
    marketplace: str = "com",
    sort_newest: bool = True,
    seller_amazon: bool = True,
    sections: list[str] = None,
    max_pages_per_filter: int = 2,
    max_filters: int = 50,
    wait_between: int = WAIT_BETWEEN_FILTERS,
):
    """Systematycznie scrapuj Amazon używając filtrów z sidebara.
    
    Pipeline:
    1. Discover — nawiguj do searcha, wyciągnij filtry z sidebara
    2. Scrape — dla każdego filtra: nawiguj + extract produkty
    3. Sync — deduplikuj + upsert do DB
    4. Report — podsumowanie
    
    Args:
        keyword: szukana fraza (default: "graphic t shirt")
        marketplace: "com" lub "co.uk"
        sort_newest: sortuj Newest Arrivals
        seller_amazon: filtruj Sold by Amazon
        sections: lista sekcji filtrów do scrapowania (None = FILTER_SECTIONS_PRIORITY)
        max_pages_per_filter: max stron na filtr
        max_filters: max liczba filtrów do przejścia (safety limit)
        wait_between: sekundy między filtrami
    """
    import time as _time
    start_time = _time.time()

    sections = sections or FILTER_SECTIONS_PRIORITY
    print(f"🔎 Systematic Filter Scraper — '{keyword}' @ amazon.{marketplace}")
    print(f"   sort=newest={sort_newest}, seller_amazon={seller_amazon}")
    print(f"   Sekcje: {', '.join(sections[:6])}{'...' if len(sections) > 6 else ''}")
    print(f"   max_pages={max_pages_per_filter}, max_filters={max_filters}")

    # Log run
    run_id = log_scrape_run(
        "filter_discovery", marketplace=marketplace,
        keywords_count=len(sections), source="openclaw",
    )

    try:
        # ── Step 1: Discover filters ──
        print(f"\n{'─'*50}")
        print("🔍 STEP 1: Odkrywanie filtrów z sidebara")
        filters_by_section = discover_sidebar_filters(
            keyword, marketplace, sort_newest, seller_amazon, sections,
        )

        total_filters = sum(len(v) for v in filters_by_section.values())
        if total_filters == 0:
            print("⚠️ Nie znaleziono żadnych filtrów! Sprawdź URL i sidebar.")
            finish_scrape_run(
                run_id, products_found=0,
                duration_seconds=int(_time.time() - start_time),
                status="failed", error="No filters found",
            )
            return {"error": "No filters found"}

        # Limit total filters
        capped = total_filters > max_filters
        if capped:
            print(f"⚠️ Za dużo filtrów ({total_filters}), limituję do {max_filters}")

        # ── Step 2: Systematically scrape each filter ──
        print(f"\n{'─'*50}")
        print(f"🏷️ STEP 2: Scraping {min(total_filters, max_filters)} filtrów")

        all_products = []
        products_by_filter = {}
        filter_count = 0

        for section, items in filters_by_section.items():
            if filter_count >= max_filters:
                break

            print(f"\n  📂 Sekcja: {section} ({len(items)} filtrów)")

            for f in items:
                if filter_count >= max_filters:
                    break

                filter_key = f"{section}/{f['name']}"
                print(f"    🏷️ [{filter_count+1}/{min(total_filters, max_filters)}] "
                      f"{filter_key}")

                try:
                    products = scrape_single_filter(
                        filter_url=f["url"],
                        filter_name=f["name"],
                        filter_section=section,
                        marketplace=marketplace,
                        max_pages=max_pages_per_filter,
                    )
                    products_by_filter[filter_key] = len(products)
                    all_products.extend(products)
                    print(f"      → {len(products)} produktów")
                except Exception as e:
                    products_by_filter[filter_key] = 0
                    print(f"      ❌ Błąd: {e}")

                filter_count += 1

                # Rate limit between filters
                if filter_count < min(total_filters, max_filters):
                    _time.sleep(wait_between)

        # ── Step 3: Sync to DB ──
        print(f"\n{'─'*50}")
        print(f"💾 STEP 3: Sync do DB ({len(all_products)} produktów pre-dedup)")
        db_stats = batch_sync_to_db(all_products)

        # ── Step 4: Report ──
        print(f"\n{'─'*50}")
        print("📊 STEP 4: Raport")
        report = filter_scrape_report(filters_by_section, products_by_filter, db_stats)

        duration = int(_time.time() - start_time)
        finish_scrape_run(
            run_id,
            products_found=report["total_products_found"],
            products_with_bsr=0,
            duration_seconds=duration,
            status="completed",
        )
        print(f"\n⏱️ Czas: {duration // 60}m {duration % 60}s")
        return report

    except Exception as e:
        duration = int(_time.time() - start_time)
        finish_scrape_run(
            run_id, products_found=len(all_products) if 'all_products' in dir() else 0,
            duration_seconds=duration, status="failed", error=str(e)[:500],
        )
        raise


# ── Quick Runs ────────────────────────────────────────────────

@flow(name="quick-filter-scraper", log_prints=True)
def quick_filter_scraper(
    marketplace: str = "com",
    sections: list[str] = None,
    max_filters: int = 10,
):
    """Szybki run — tylko top sekcje, max 10 filtrów, 1 strona."""
    sections = sections or ["Themes", "Pattern", "Occasion"]
    return systematic_filter_scraper(
        keyword="graphic t shirt",
        marketplace=marketplace,
        sort_newest=True,
        seller_amazon=True,
        sections=sections,
        max_pages_per_filter=1,
        max_filters=max_filters,
        wait_between=8,
    )


if __name__ == "__main__":
    # Quick test — odkryj filtry i scrapuj top 5
    quick_filter_scraper(marketplace="com", max_filters=5)
