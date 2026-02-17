"""DB operations for Oxylabs scraping data.

Extends existing tshirt_scraper/db.py patterns.
Uses psycopg2 + raw SQL (same as rest of codebase).
"""
import json
import hashlib
import logging
from datetime import date, datetime
from contextlib import contextmanager

import psycopg2

from .config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD
from .merch_detector import is_merch_by_amazon

logger = logging.getLogger(__name__)


@contextmanager
def get_connection():
    conn = psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def run_migration():
    """Add Oxylabs columns to existing tables + create quota table. Idempotent."""
    migration_sql = """
    -- Extend amazon_products
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS sales_ranks JSONB;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS primary_bsr INTEGER;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS primary_bsr_category TEXT;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS sales_volume TEXT;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS last_enriched TIMESTAMPTZ;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS date_first_available DATE;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS bought_past_month INTEGER;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS is_merch_by_amazon BOOLEAN DEFAULT FALSE;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS merch_signals JSONB;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS search_results_count INTEGER;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS seller TEXT;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS brand TEXT;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS parent_asin TEXT;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS discovery_source TEXT;

    -- Extend keyword_competition
    ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS oxylabs_total_results INTEGER;
    ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS oxylabs_competition_level TEXT;
    ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS oxylabs_relevance_ratio DECIMAL;
    ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS oxylabs_analyzed_at TIMESTAMPTZ;
    ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS estimated_search_volume INTEGER;
    ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS estimated_volume_score DECIMAL;
    ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS estimated_volume_confidence TEXT;
    ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS estimated_volume_method TEXT;

    -- Extend niche_scores
    ALTER TABLE niche_scores ADD COLUMN IF NOT EXISTS competition_count INTEGER;
    ALTER TABLE niche_scores ADD COLUMN IF NOT EXISTS competition_level TEXT;
    ALTER TABLE niche_scores ADD COLUMN IF NOT EXISTS trends_data JSONB;

    -- Extend bsr_daily_snapshots
    ALTER TABLE bsr_daily_snapshots ADD COLUMN IF NOT EXISTS rating DECIMAL;
    ALTER TABLE bsr_daily_snapshots ADD COLUMN IF NOT EXISTS reviews_count INTEGER;
    ALTER TABLE bsr_daily_snapshots ADD COLUMN IF NOT EXISTS bsr_category TEXT;
    ALTER TABLE bsr_daily_snapshots ADD COLUMN IF NOT EXISTS source TEXT DEFAULT 'openclaw';

    -- New: quota tracking
    CREATE TABLE IF NOT EXISTS oxylabs_quota_usage (
        id SERIAL PRIMARY KEY,
        api_key_hash VARCHAR(16) NOT NULL,
        source VARCHAR(50) NOT NULL,
        response_status INTEGER,
        response_time_ms INTEGER,
        monthly_remaining INTEGER,
        hourly_remaining INTEGER,
        recorded_at TIMESTAMPTZ DEFAULT NOW()
    );

    -- Indexes
    CREATE INDEX IF NOT EXISTS idx_products_primary_bsr ON amazon_products(primary_bsr) WHERE primary_bsr IS NOT NULL;
    CREATE INDEX IF NOT EXISTS idx_products_last_enriched ON amazon_products(last_enriched);
    CREATE INDEX IF NOT EXISTS idx_quota_recorded ON oxylabs_quota_usage(recorded_at);
    """
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(migration_sql)
        logger.info("Migration completed successfully")


def upsert_product_with_bsr(search_data: dict, detail_content: dict,
                            keyword: str, marketplace: str = "com",
                            search_results_count: int = None):
    """Upsert product ONLY if it has BSR. Combines search + detail data.
    
    RULE: No BSR = no save. This is the ONLY way to add products.
    """
    asin = search_data.get("asin", "")
    if not asin:
        return

    # Parse BSR — REQUIRED
    sales_ranks_raw = detail_content.get("sales_rank", [])
    sales_ranks = [r for r in sales_ranks_raw if isinstance(r, dict) and r.get("rank") is not None]
    if not sales_ranks:
        raise ValueError(f"Product {asin} has no BSR — refusing to save")

    # Separate overall (Clothing, Shoes & Jewelry) from subcategory BSR
    overall_bsr = None
    category_bsr = None
    primary_cat = None
    for sr in sales_ranks:
        ladder = sr.get("ladder", [])
        cat_name = ""
        if ladder:
            last = ladder[-1]
            cat_name = last.get("name", "") if isinstance(last, dict) else str(last)
        if "clothing" in cat_name.lower() and "shoes" in cat_name.lower():
            overall_bsr = sr.get("rank")
        elif category_bsr is None or sr.get("rank", 999999999) < category_bsr:
            category_bsr = sr.get("rank")
            primary_cat = cat_name

    # Fallback: if no explicit overall found, use largest rank as overall
    if overall_bsr is None:
        overall_bsr = max(sr.get("rank", 0) for sr in sales_ranks)
    if category_bsr is None:
        best = min(sales_ranks, key=lambda r: r.get("rank", 999999999))
        category_bsr = best.get("rank")
        ladder = best.get("ladder", [])
        if ladder:
            last = ladder[-1]
            primary_cat = last.get("name", "") if isinstance(last, dict) else str(last)

    primary_bsr = category_bsr

    today = date.today().isoformat()

    # Price: prefer detail, fallback to search
    price = detail_content.get("price") or search_data.get("price")
    if isinstance(price, dict):
        price = price.get("price") or price.get("current_price")
    elif isinstance(price, str):
        try:
            price = float(price.replace("$", "").replace(",", "").strip())
        except (ValueError, AttributeError):
            price = None

    title = detail_content.get("title") or search_data.get("title", "")
    brand = detail_content.get("brand")
    rating = detail_content.get("rating") or search_data.get("rating")
    reviews = (detail_content.get("reviews_count") or search_data.get("reviews_count")
               or search_data.get("ratings_total"))
    sales_volume = detail_content.get("sales_volume")
    parent_asin = detail_content.get("parent_asin") or search_data.get("parent_asin")
    bought_past_month = detail_content.get("bought_past_month")
    if isinstance(bought_past_month, str):
        digits = "".join(ch for ch in bought_past_month if ch.isdigit())
        bought_past_month = int(digits) if digits else None
    image = search_data.get("url_image") or search_data.get("image")
    url = search_data.get("url") or f"https://www.amazon.com/dp/{asin}"

    # Merch by Amazon detection — zero extra API calls, uses same detail_content
    merch_flag, merch_signals = is_merch_by_amazon(detail_content)

    price_entry = json.dumps({"date": today, "price": price})
    keywords_json = json.dumps([keyword])
    merch_signals_json = json.dumps(merch_signals) if merch_signals else None

    with get_connection() as conn:
        cur = conn.cursor()
        # Main product upsert — always has BSR + merch detection
        cur.execute("""
            INSERT INTO amazon_products 
                (asin, marketplace, title, image_url, product_url,
                 price, currency, price_history, rating, review_count,
                 date_added, source, keywords, first_seen_at, last_updated_at,
                 discovery_source, primary_bsr, primary_bsr_category,
                 bsr_overall, bsr_category, sales_ranks, sales_volume,
                 bought_past_month, parent_asin, brand, last_enriched,
                 is_merch_by_amazon, merch_signals, search_results_count)
            VALUES (%s, %s, %s, %s, %s, %s, 'USD', %s::jsonb, %s, %s,
                    %s, 'oxylabs_rapidapi', %s::jsonb, NOW(), NOW(), 'search',
                    %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, NOW(),
                    %s, %s::jsonb, %s)
            ON CONFLICT (asin, marketplace) DO UPDATE SET
                title = COALESCE(EXCLUDED.title, amazon_products.title),
                price = COALESCE(EXCLUDED.price, amazon_products.price),
                price_history = amazon_products.price_history || %s::jsonb,
                rating = COALESCE(EXCLUDED.rating, amazon_products.rating),
                review_count = COALESCE(EXCLUDED.review_count, amazon_products.review_count),
                primary_bsr = EXCLUDED.primary_bsr,
                primary_bsr_category = EXCLUDED.primary_bsr_category,
                bsr_overall = EXCLUDED.bsr_overall,
                bsr_category = EXCLUDED.bsr_category,
                sales_ranks = EXCLUDED.sales_ranks,
                sales_volume = COALESCE(EXCLUDED.sales_volume, amazon_products.sales_volume),
                bought_past_month = COALESCE(EXCLUDED.bought_past_month, amazon_products.bought_past_month),
                parent_asin = COALESCE(EXCLUDED.parent_asin, amazon_products.parent_asin),
                brand = COALESCE(EXCLUDED.brand, amazon_products.brand),
                is_merch_by_amazon = EXCLUDED.is_merch_by_amazon,
                merch_signals = EXCLUDED.merch_signals,
                search_results_count = COALESCE(EXCLUDED.search_results_count, amazon_products.search_results_count),
                last_enriched = NOW(),
                last_updated_at = NOW(),
                source = CASE WHEN amazon_products.source = 'openclaw' 
                         THEN amazon_products.source ELSE EXCLUDED.source END,
                keywords = (
                    SELECT jsonb_agg(DISTINCT val) FROM (
                        SELECT jsonb_array_elements(amazon_products.keywords) AS val
                        UNION
                        SELECT jsonb_array_elements(EXCLUDED.keywords) AS val
                    ) sub
                )
        """, (
            asin, marketplace, title, image, url,
            price, f'[{price_entry}]', rating, reviews,
            today, keywords_json,
            primary_bsr, primary_cat, overall_bsr, primary_cat,
            json.dumps(sales_ranks), sales_volume, bought_past_month, parent_asin, brand,
            merch_flag, merch_signals_json, search_results_count,
            f'[{price_entry}]',
        ))

        # BSR daily snapshot
        cur.execute("""
            INSERT INTO bsr_daily_snapshots (asin, marketplace, bsr, price, rating, reviews_count, bsr_category, source, snapshot_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'oxylabs_rapidapi', CURRENT_DATE)
            ON CONFLICT (asin, marketplace, snapshot_date) DO UPDATE SET
                bsr = EXCLUDED.bsr, price = EXCLUDED.price,
                rating = EXCLUDED.rating, reviews_count = EXCLUDED.reviews_count,
                source = EXCLUDED.source
        """, (asin, marketplace, primary_bsr, price, rating, reviews, primary_cat))


def upsert_product_from_search(product_data: dict, keyword: str, marketplace: str = "com"):
    """Upsert a product from amazon_search organic results into DB.
    
    Extracts brand, sales_volume, and runs merch detection from search data.
    """
    asin = product_data.get("asin", "")
    if not asin:
        return

    today = date.today().isoformat()
    price = product_data.get("price")
    if isinstance(price, dict):
        price = price.get("price") or price.get("current_price")
    elif isinstance(price, str):
        try:
            price = float(price.replace("$", "").replace(",", "").strip())
        except (ValueError, AttributeError):
            price = None

    title = product_data.get("title", "")
    rating = product_data.get("rating")
    reviews = product_data.get("reviews_count") or product_data.get("ratings_total")
    image = product_data.get("url_image") or product_data.get("image")
    url = product_data.get("url") or f"https://www.amazon.com/dp/{asin}"
    brand = product_data.get("brand")
    sales_volume_raw = product_data.get("sales_volume")

    # Parse "200+ bought in past month" → 200
    bought_past_month = None
    if isinstance(sales_volume_raw, str):
        digits = "".join(ch for ch in sales_volume_raw.split("bought")[0] if ch.isdigit())
        bought_past_month = int(digits) if digits else None
    elif isinstance(sales_volume_raw, (int, float)):
        bought_past_month = int(sales_volume_raw)

    # Merch detection from search data (brand + price signals available)
    merch_flag, merch_signals = is_merch_by_amazon({
        "brand": brand,
        "price": price,
        "title": title,
    })
    merch_signals_json = json.dumps(merch_signals) if merch_signals else None

    price_entry = json.dumps({"date": today, "price": price})
    keywords_json = json.dumps([keyword])

    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO amazon_products 
                (asin, marketplace, title, image_url, product_url,
                 price, currency, price_history, rating, review_count,
                 date_added, source, keywords, first_seen_at, last_updated_at,
                 discovery_source, brand, bought_past_month,
                 is_merch_by_amazon, merch_signals)
            VALUES (%s, %s, %s, %s, %s, %s, 'USD', %s::jsonb, %s, %s,
                    %s, 'oxylabs_rapidapi', %s::jsonb, NOW(), NOW(), 'search',
                    %s, %s, %s, %s::jsonb)
            ON CONFLICT (asin, marketplace) DO UPDATE SET
                title = COALESCE(EXCLUDED.title, amazon_products.title),
                price = COALESCE(EXCLUDED.price, amazon_products.price),
                price_history = amazon_products.price_history || %s::jsonb,
                rating = COALESCE(EXCLUDED.rating, amazon_products.rating),
                review_count = COALESCE(EXCLUDED.review_count, amazon_products.review_count),
                brand = COALESCE(EXCLUDED.brand, amazon_products.brand),
                bought_past_month = COALESCE(EXCLUDED.bought_past_month, amazon_products.bought_past_month),
                is_merch_by_amazon = CASE 
                    WHEN amazon_products.last_enriched IS NOT NULL THEN amazon_products.is_merch_by_amazon
                    ELSE EXCLUDED.is_merch_by_amazon END,
                merch_signals = CASE 
                    WHEN amazon_products.last_enriched IS NOT NULL THEN amazon_products.merch_signals
                    ELSE EXCLUDED.merch_signals END,
                last_updated_at = NOW(),
                source = CASE WHEN amazon_products.source = 'openclaw' 
                         THEN amazon_products.source ELSE EXCLUDED.source END,
                keywords = (
                    SELECT jsonb_agg(DISTINCT val) FROM (
                        SELECT jsonb_array_elements(amazon_products.keywords) AS val
                        UNION
                        SELECT jsonb_array_elements(EXCLUDED.keywords) AS val
                    ) sub
                )
        """, (
            asin, marketplace, title, image, url,
            price, f'[{price_entry}]', rating, reviews,
            today, keywords_json,
            brand, bought_past_month, merch_flag, merch_signals_json,
            f'[{price_entry}]',
        ))


def upsert_product_enriched(asin: str, content: dict, marketplace: str = "com"):
    """Update product with full details from amazon_product (BSR, brand, etc)."""
    # Parse sales_rank array — separate overall from subcategory
    sales_ranks_raw = content.get("sales_rank", [])
    sales_ranks = [r for r in sales_ranks_raw if isinstance(r, dict) and r.get("rank") is not None]
    overall_bsr = None
    category_bsr = None
    primary_cat = None
    for sr in sales_ranks:
        ladder = sr.get("ladder", [])
        cat_name = ""
        if ladder:
            last = ladder[-1]
            cat_name = last.get("name", "") if isinstance(last, dict) else str(last)
        if "clothing" in cat_name.lower() and "shoes" in cat_name.lower():
            overall_bsr = sr.get("rank")
        elif category_bsr is None or sr.get("rank", 999999999) < category_bsr:
            category_bsr = sr.get("rank")
            primary_cat = cat_name

    if overall_bsr is None and sales_ranks:
        overall_bsr = max(sr.get("rank", 0) for sr in sales_ranks)
    if category_bsr is None and sales_ranks:
        best = min(sales_ranks, key=lambda r: r.get("rank", 999999999))
        category_bsr = best.get("rank")
        ladder = best.get("ladder", [])
        if ladder:
            last = ladder[-1]
            primary_cat = last.get("name", "") if isinstance(last, dict) else str(last)

    primary_bsr = category_bsr

    price = content.get("price")
    brand = content.get("brand")
    rating = content.get("rating")
    reviews = content.get("reviews_count")
    sales_volume = content.get("sales_volume")
    parent_asin = content.get("parent_asin")
    bought_past_month = content.get("bought_past_month")
    if isinstance(bought_past_month, str):
        digits = "".join(ch for ch in bought_past_month if ch.isdigit())
        bought_past_month = int(digits) if digits else None

    # Merch detection on enrichment data
    merch_flag, merch_signals = is_merch_by_amazon(content)
    merch_signals_json = json.dumps(merch_signals) if merch_signals else None

    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            UPDATE amazon_products SET
                primary_bsr = %s,
                primary_bsr_category = %s,
                bsr_overall = COALESCE(%s, bsr_overall),
                bsr_category = COALESCE(%s, bsr_category),
                sales_ranks = %s::jsonb,
                sales_volume = %s,
                bought_past_month = COALESCE(%s, bought_past_month),
                parent_asin = COALESCE(%s, parent_asin),
                brand = COALESCE(%s, brand),
                price = COALESCE(%s, price),
                rating = COALESCE(%s, rating),
                review_count = COALESCE(%s, review_count),
                is_merch_by_amazon = %s,
                merch_signals = %s::jsonb,
                last_enriched = NOW(),
                last_updated_at = NOW()
            WHERE asin = %s AND marketplace = %s
        """, (
            primary_bsr, primary_cat,
            overall_bsr, primary_cat,
            json.dumps(sales_ranks),
            sales_volume, bought_past_month, parent_asin, brand, price, rating, reviews,
            merch_flag, merch_signals_json,
            asin, marketplace,
        ))

        # Also save BSR snapshot
        if primary_bsr:
            cur.execute("""
                INSERT INTO bsr_daily_snapshots (asin, marketplace, bsr, price, rating, reviews_count, bsr_category, source, snapshot_date)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'oxylabs_rapidapi', CURRENT_DATE)
                ON CONFLICT (asin, marketplace, snapshot_date) DO UPDATE SET
                    bsr = EXCLUDED.bsr, price = EXCLUDED.price,
                    rating = EXCLUDED.rating, reviews_count = EXCLUDED.reviews_count,
                    source = EXCLUDED.source
            """, (asin, marketplace, primary_bsr, price, rating, reviews, primary_cat))


def save_competition(
    keyword: str,
    total_results: int,
    page_used: int,
    organic_count: int,
    marketplace: str = "com",
    estimated_search_volume: int = None,
    estimated_volume_score: float = None,
    estimated_volume_confidence: str = None,
    estimated_volume_method: str = None,
):
    """Save keyword competition analysis."""
    # Classify competition level based on total search results
    if total_results >= 2000:
        level = "SATURATED"
    elif total_results >= 1200:
        level = "VERY_HIGH"
    elif total_results >= 800:
        level = "HIGH"
    elif total_results >= 500:
        level = "MEDIUM"
    else:
        level = "LOW"

    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO keyword_competition (keyword, marketplace, total_results, analyzed_at,
                                             oxylabs_total_results, oxylabs_competition_level, oxylabs_analyzed_at,
                                             estimated_search_volume, estimated_volume_score, estimated_volume_confidence, estimated_volume_method)
            VALUES (%s, %s, %s, NOW(), %s, %s, NOW(), %s, %s, %s, %s)
            ON CONFLICT (keyword, marketplace) DO UPDATE SET
                total_results = EXCLUDED.total_results,
                oxylabs_total_results = EXCLUDED.oxylabs_total_results,
                oxylabs_competition_level = EXCLUDED.oxylabs_competition_level,
                estimated_search_volume = COALESCE(EXCLUDED.estimated_search_volume, keyword_competition.estimated_search_volume),
                estimated_volume_score = COALESCE(EXCLUDED.estimated_volume_score, keyword_competition.estimated_volume_score),
                estimated_volume_confidence = COALESCE(EXCLUDED.estimated_volume_confidence, keyword_competition.estimated_volume_confidence),
                estimated_volume_method = COALESCE(EXCLUDED.estimated_volume_method, keyword_competition.estimated_volume_method),
                oxylabs_analyzed_at = NOW()
        """, (
            keyword, marketplace, total_results, total_results, level,
            estimated_search_volume, estimated_volume_score, estimated_volume_confidence, estimated_volume_method
        ))

    return level


def get_products_needing_enrichment(limit: int = 50) -> list[str]:
    """Get ASINs that need BSR enrichment."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT asin FROM amazon_products
            WHERE (primary_bsr IS NULL OR last_enriched < NOW() - INTERVAL '24 hours')
              AND source = 'oxylabs_rapidapi'
            ORDER BY last_updated_at DESC
            LIMIT %s
        """, (limit,))
        return [row[0] for row in cur.fetchall()]


def log_quota(key_suffix: str, source: str, status: int,
              time_ms: int, monthly_rem: int = None, hourly_rem: int = None):
    """Log API usage for monitoring."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO oxylabs_quota_usage 
                (api_key_hash, source, response_status, response_time_ms, 
                 monthly_remaining, hourly_remaining)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (key_suffix, source, status, time_ms, monthly_rem, hourly_rem))


def run_harvest_migration():
    """Add tables for ASIN harvest pipeline. Idempotent."""
    migration_sql = """
    -- MerchDominator product history snapshots
    CREATE TABLE IF NOT EXISTS md_product_history (
        id SERIAL PRIMARY KEY,
        asin VARCHAR(20) NOT NULL,
        marketplace VARCHAR(10) DEFAULT 'us',
        bsr_date DATE NOT NULL,
        rank INTEGER,
        price DECIMAL(10,2),
        estimated_sales INTEGER,
        source TEXT DEFAULT 'merchdominator',
        recorded_at TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE(asin, marketplace, bsr_date)
    );

    -- Harvest run tracking
    CREATE TABLE IF NOT EXISTS harvest_runs (
        id SERIAL PRIMARY KEY,
        query TEXT NOT NULL,
        combos_used INTEGER,
        unique_asins INTEGER,
        enriched INTEGER,
        not_in_md INTEGER,
        errors INTEGER DEFAULT 0,
        oxylabs_queries_used INTEGER,
        quota_remaining INTEGER,
        elapsed_seconds DECIMAL(10,1),
        started_at TIMESTAMPTZ DEFAULT NOW(),
        finished_at TIMESTAMPTZ
    );

    -- Staging table: raw Oxylabs search results, pre-enrichment
    CREATE TABLE IF NOT EXISTS staging_products (
        id SERIAL PRIMARY KEY,
        asin VARCHAR(20) NOT NULL,
        marketplace VARCHAR(10) DEFAULT 'com',
        title TEXT,
        brand TEXT,
        price DECIMAL(10,2),
        currency VARCHAR(5) DEFAULT 'USD',
        rating DECIMAL(3,1),
        review_count INTEGER,
        sales_volume TEXT,
        bought_past_month INTEGER,
        image_url TEXT,
        product_url TEXT,
        is_prime BOOLEAN DEFAULT FALSE,
        is_best_seller BOOLEAN DEFAULT FALSE,
        is_amazons_choice BOOLEAN DEFAULT FALSE,
        search_position INTEGER,
        search_results_count INTEGER,
        keywords JSONB DEFAULT '[]'::jsonb,
        is_merch_by_amazon BOOLEAN DEFAULT FALSE,
        merch_signals JSONB,
        md_enriched BOOLEAN DEFAULT FALSE,
        promoted BOOLEAN DEFAULT FALSE,
        first_seen_at TIMESTAMPTZ DEFAULT NOW(),
        last_seen_at TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE(asin, marketplace)
    );

    -- Indexes
    CREATE INDEX IF NOT EXISTS idx_md_history_asin ON md_product_history(asin);
    CREATE INDEX IF NOT EXISTS idx_md_history_date ON md_product_history(bsr_date);
    CREATE INDEX IF NOT EXISTS idx_md_history_asin_date ON md_product_history(asin, bsr_date DESC);
    CREATE INDEX IF NOT EXISTS idx_harvest_runs_started ON harvest_runs(started_at DESC);
    CREATE INDEX IF NOT EXISTS idx_staging_not_enriched ON staging_products(md_enriched) WHERE md_enriched = FALSE;
    CREATE INDEX IF NOT EXISTS idx_staging_not_promoted ON staging_products(promoted) WHERE promoted = FALSE AND md_enriched = TRUE;

    -- Add md_enriched flag to amazon_products
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS md_enriched BOOLEAN DEFAULT FALSE;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS md_latest_bsr INTEGER;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS md_latest_sales INTEGER;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS md_data_points INTEGER;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS md_oldest_date DATE;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS md_newest_date DATE;
    ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS md_enriched_at TIMESTAMPTZ;

    CREATE INDEX IF NOT EXISTS idx_products_md_enriched ON amazon_products(md_enriched) WHERE md_enriched = TRUE;
    """
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(migration_sql)
        logger.info("Harvest migration completed successfully")


def upsert_staging_product(item: dict, keyword: str, search_results_count: int = None,
                           marketplace: str = "com"):
    """Save Oxylabs search organic item to staging_products."""
    asin = item.get("asin", "")
    if not asin:
        return

    price = item.get("price")
    if isinstance(price, str):
        try:
            price = float(price.replace("$", "").replace(",", "").strip())
        except (ValueError, AttributeError):
            price = None

    brand = item.get("brand")
    sales_volume_raw = item.get("sales_volume")
    bought_past_month = None
    if isinstance(sales_volume_raw, str):
        digits = "".join(ch for ch in sales_volume_raw.split("bought")[0] if ch.isdigit())
        bought_past_month = int(digits) if digits else None

    # Merch detection from search data
    merch_flag, merch_signals = is_merch_by_amazon({
        "brand": brand, "price": price, "title": item.get("title", ""),
    })
    merch_signals_json = json.dumps(merch_signals) if merch_signals else None
    keywords_json = json.dumps([keyword])

    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO staging_products
                (asin, marketplace, title, brand, price, rating, review_count,
                 sales_volume, bought_past_month, image_url, product_url,
                 is_prime, is_best_seller, is_amazons_choice, search_position,
                 search_results_count, keywords, is_merch_by_amazon, merch_signals)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb)
            ON CONFLICT (asin, marketplace) DO UPDATE SET
                title = COALESCE(EXCLUDED.title, staging_products.title),
                brand = COALESCE(EXCLUDED.brand, staging_products.brand),
                price = COALESCE(EXCLUDED.price, staging_products.price),
                rating = COALESCE(EXCLUDED.rating, staging_products.rating),
                review_count = COALESCE(EXCLUDED.review_count, staging_products.review_count),
                sales_volume = COALESCE(EXCLUDED.sales_volume, staging_products.sales_volume),
                bought_past_month = COALESCE(EXCLUDED.bought_past_month, staging_products.bought_past_month),
                is_prime = EXCLUDED.is_prime,
                is_best_seller = EXCLUDED.is_best_seller,
                is_amazons_choice = EXCLUDED.is_amazons_choice,
                search_position = LEAST(staging_products.search_position, EXCLUDED.search_position),
                search_results_count = COALESCE(EXCLUDED.search_results_count, staging_products.search_results_count),
                is_merch_by_amazon = EXCLUDED.is_merch_by_amazon OR staging_products.is_merch_by_amazon,
                merch_signals = COALESCE(EXCLUDED.merch_signals, staging_products.merch_signals),
                last_seen_at = NOW(),
                keywords = (
                    SELECT jsonb_agg(DISTINCT val) FROM (
                        SELECT jsonb_array_elements(staging_products.keywords) AS val
                        UNION
                        SELECT jsonb_array_elements(EXCLUDED.keywords) AS val
                    ) sub
                )
        """, (
            asin, marketplace, item.get("title"), brand, price,
            item.get("rating"), item.get("reviews_count"),
            sales_volume_raw, bought_past_month,
            item.get("url_image") or item.get("image"),
            item.get("url") or f"https://www.amazon.com/dp/{asin}",
            item.get("is_prime", False), item.get("best_seller", False),
            item.get("is_amazons_choice", False), item.get("pos"),
            search_results_count, keywords_json,
            merch_flag, merch_signals_json,
        ))


def get_staging_asins_for_enrichment(limit: int = 500) -> list[str]:
    """Get ASINs from staging that haven't been MD-enriched yet."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT asin FROM staging_products
            WHERE md_enriched = FALSE
            ORDER BY first_seen_at ASC
            LIMIT %s
        """, (limit,))
        return [row[0] for row in cur.fetchall()]


def mark_staging_enriched(asin: str, found: bool, marketplace: str = "com"):
    """Mark a staging product as MD-enriched (whether found or not)."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            UPDATE staging_products SET md_enriched = TRUE
            WHERE asin = %s AND marketplace = %s
        """, (asin, marketplace))


def promote_to_live(asin: str, md_result, marketplace: str = "com"):
    """Promote a staging product to live amazon_products after MD enrichment.
    
    Only products found in MerchDominator get promoted (they have BSR + sales data).
    Combines staging (Oxylabs) data + MD enrichment data into complete product.
    """
    with get_connection() as conn:
        cur = conn.cursor()

        # Get staging data
        cur.execute("""
            SELECT title, brand, price, rating, review_count,
                   sales_volume, bought_past_month, image_url, product_url,
                   is_prime, is_best_seller, is_amazons_choice, search_position,
                   search_results_count, keywords, is_merch_by_amazon, merch_signals
            FROM staging_products
            WHERE asin = %s AND marketplace = %s
        """, (asin, marketplace))
        row = cur.fetchone()
        if not row:
            return

        (title, brand, price, rating, review_count,
         sales_volume, bought_past_month, image_url, product_url,
         is_prime, is_best_seller, is_amazons_choice, search_position,
         search_results_count, keywords, is_merch, merch_signals) = row

        today = date.today().isoformat()
        price_entry = json.dumps({"date": today, "price": float(price) if price else None})

        # Upsert into live amazon_products with complete data
        cur.execute("""
            INSERT INTO amazon_products
                (asin, marketplace, title, brand, price, currency,
                 price_history, rating, review_count,
                 sales_volume, bought_past_month,
                 image_url, product_url,
                 search_results_count, keywords,
                 is_merch_by_amazon, merch_signals,
                 primary_bsr, bsr_overall, primary_bsr_category,
                 md_enriched, md_latest_bsr, md_latest_sales,
                 md_data_points, md_oldest_date, md_newest_date, md_enriched_at,
                 date_added, source, first_seen_at, last_updated_at,
                 discovery_source)
            VALUES (%s, %s, %s, %s, %s, 'USD',
                    %s::jsonb, %s, %s,
                    %s, %s,
                    %s, %s,
                    %s, %s::jsonb,
                    %s, %s::jsonb,
                    %s, %s, 'Clothing, Shoes & Jewelry',
                    TRUE, %s, %s,
                    %s, %s, %s, NOW(),
                    %s, 'oxylabs_rapidapi', NOW(), NOW(),
                    'harvest')
            ON CONFLICT (asin, marketplace) DO UPDATE SET
                title = COALESCE(EXCLUDED.title, amazon_products.title),
                brand = COALESCE(EXCLUDED.brand, amazon_products.brand),
                price = COALESCE(EXCLUDED.price, amazon_products.price),
                price_history = amazon_products.price_history || %s::jsonb,
                rating = COALESCE(EXCLUDED.rating, amazon_products.rating),
                review_count = COALESCE(EXCLUDED.review_count, amazon_products.review_count),
                sales_volume = COALESCE(EXCLUDED.sales_volume, amazon_products.sales_volume),
                bought_past_month = COALESCE(EXCLUDED.bought_past_month, amazon_products.bought_past_month),
                search_results_count = COALESCE(EXCLUDED.search_results_count, amazon_products.search_results_count),
                is_merch_by_amazon = EXCLUDED.is_merch_by_amazon OR amazon_products.is_merch_by_amazon,
                merch_signals = COALESCE(EXCLUDED.merch_signals, amazon_products.merch_signals),
                primary_bsr = COALESCE(EXCLUDED.primary_bsr, amazon_products.primary_bsr),
                bsr_overall = COALESCE(EXCLUDED.bsr_overall, amazon_products.bsr_overall),
                md_enriched = TRUE,
                md_latest_bsr = EXCLUDED.md_latest_bsr,
                md_latest_sales = EXCLUDED.md_latest_sales,
                md_data_points = EXCLUDED.md_data_points,
                md_oldest_date = EXCLUDED.md_oldest_date,
                md_newest_date = EXCLUDED.md_newest_date,
                md_enriched_at = NOW(),
                last_updated_at = NOW(),
                keywords = (
                    SELECT jsonb_agg(DISTINCT val) FROM (
                        SELECT jsonb_array_elements(amazon_products.keywords) AS val
                        UNION
                        SELECT jsonb_array_elements(EXCLUDED.keywords) AS val
                    ) sub
                )
        """, (
            asin, marketplace, title, brand, price,
            f'[{price_entry}]', rating, review_count,
            sales_volume, bought_past_month,
            image_url, product_url,
            search_results_count, json.dumps(keywords) if isinstance(keywords, list) else keywords,
            is_merch, json.dumps(merch_signals) if isinstance(merch_signals, list) else merch_signals,
            None, md_result.latest_bsr,  # primary_bsr=NULL (no subcategory from search), bsr_overall=MD BSR
            md_result.latest_bsr, md_result.latest_sales,
            md_result.data_points, md_result.oldest_date, md_result.newest_date,
            today,
            f'[{price_entry}]',
        ))

        # Mark staging as promoted + enriched
        cur.execute("""
            UPDATE staging_products SET promoted = TRUE, md_enriched = TRUE
            WHERE asin = %s AND marketplace = %s
        """, (asin, marketplace))


def save_md_history(asin: str, history_points: list, marketplace: str = "us"):
    """Save MerchDominator history points for an ASIN (batch upsert)."""
    if not history_points:
        return 0

    from psycopg2.extras import execute_values
    with get_connection() as conn:
        cur = conn.cursor()
        values = [(asin, marketplace, p.bsr_date, p.rank, p.price, p.estimated_sales)
                  for p in history_points]
        try:
            execute_values(cur, """
                INSERT INTO md_product_history (asin, marketplace, bsr_date, rank, price, estimated_sales)
                VALUES %s
                ON CONFLICT (asin, marketplace, bsr_date) DO UPDATE SET
                    rank = EXCLUDED.rank,
                    price = EXCLUDED.price,
                    estimated_sales = EXCLUDED.estimated_sales
            """, values, page_size=500)
            return len(values)
        except Exception as e:
            logger.warning(f"Batch history save for {asin} failed: {e}")
            return 0


def update_product_md_enrichment(
    asin: str, latest_bsr: int, latest_sales: int,
    data_points: int, oldest_date: str, newest_date: str,
    marketplace: str = "com",
):
    """Update amazon_products with MerchDominator enrichment data."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            UPDATE amazon_products SET
                md_enriched = TRUE,
                md_latest_bsr = %s,
                md_latest_sales = %s,
                md_data_points = %s,
                md_oldest_date = %s,
                md_newest_date = %s,
                md_enriched_at = NOW(),
                last_updated_at = NOW()
            WHERE asin = %s AND marketplace = %s
        """, (latest_bsr, latest_sales, data_points, oldest_date, newest_date, asin, marketplace))


def save_harvest_run(run_data: dict) -> int:
    """Save harvest run stats. Returns run ID."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO harvest_runs
                (query, combos_used, unique_asins, enriched, not_in_md,
                 errors, oxylabs_queries_used, quota_remaining, elapsed_seconds,
                 started_at, finished_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            run_data.get("query"),
            run_data.get("combos_used"),
            run_data.get("unique_asins"),
            run_data.get("enriched"),
            run_data.get("not_in_md"),
            run_data.get("errors", 0),
            run_data.get("oxylabs_queries_used"),
            run_data.get("quota_remaining"),
            run_data.get("elapsed_seconds"),
            run_data.get("started_at"),
        ))
        return cur.fetchone()[0]


def get_db_stats() -> dict:
    """Quick stats for logging."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT 
                (SELECT count(*) FROM amazon_products) as total,
                (SELECT count(*) FROM amazon_products WHERE source = 'oxylabs_rapidapi') as oxylabs,
                (SELECT count(*) FROM amazon_products WHERE primary_bsr IS NOT NULL) as with_bsr,
                (SELECT count(*) FROM keyword_competition) as keywords
        """)
        row = cur.fetchone()

        # Harvest-specific stats (tables may not exist yet)
        harvest_stats = {}
        try:
            cur.execute("""
                SELECT
                    (SELECT count(*) FROM md_product_history) as md_points,
                    (SELECT count(DISTINCT asin) FROM md_product_history) as md_asins,
                    (SELECT count(*) FROM amazon_products WHERE md_enriched = TRUE) as md_enriched,
                    (SELECT count(*) FROM harvest_runs) as harvest_runs
            """)
            hrow = cur.fetchone()
            harvest_stats = {
                "md_history_points": hrow[0],
                "md_unique_asins": hrow[1],
                "md_enriched_products": hrow[2],
                "harvest_runs": hrow[3],
            }
        except Exception:
            pass

        return {
            "total_products": row[0],
            "oxylabs_products": row[1],
            "with_bsr": row[2],
            "keywords_analyzed": row[3],
            **harvest_stats,
        }
