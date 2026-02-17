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

    best = min(sales_ranks, key=lambda r: r.get("rank", 999999999))
    primary_bsr = best.get("rank")
    ladder = best.get("ladder", [])
    primary_cat = None
    if ladder:
        last = ladder[-1]
        primary_cat = last.get("name", "") if isinstance(last, dict) else str(last)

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

    # Merch by Amazon detection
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
            primary_bsr, primary_cat, primary_bsr, primary_cat,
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
    """Upsert a product from amazon_search results into DB."""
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

    price_entry = json.dumps({"date": today, "price": price})
    keywords_json = json.dumps([keyword])

    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO amazon_products 
                (asin, marketplace, title, image_url, product_url,
                 price, currency, price_history, rating, review_count,
                 date_added, source, keywords, first_seen_at, last_updated_at,
                 discovery_source)
            VALUES (%s, %s, %s, %s, %s, %s, 'USD', %s::jsonb, %s, %s,
                    %s, 'oxylabs_rapidapi', %s::jsonb, NOW(), NOW(), 'search')
            ON CONFLICT (asin, marketplace) DO UPDATE SET
                title = COALESCE(EXCLUDED.title, amazon_products.title),
                price = COALESCE(EXCLUDED.price, amazon_products.price),
                price_history = amazon_products.price_history || %s::jsonb,
                rating = COALESCE(EXCLUDED.rating, amazon_products.rating),
                review_count = COALESCE(EXCLUDED.review_count, amazon_products.review_count),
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
            f'[{price_entry}]',
        ))


def upsert_product_enriched(asin: str, content: dict, marketplace: str = "com"):
    """Update product with full details from amazon_product (BSR, brand, etc)."""
    # Parse sales_rank array
    sales_ranks_raw = content.get("sales_rank", [])
    sales_ranks = [r for r in sales_ranks_raw if isinstance(r, dict) and r.get("rank") is not None]
    primary_bsr = None
    primary_cat = None
    if sales_ranks:
        best = min(sales_ranks, key=lambda r: r.get("rank", 999999999))
        primary_bsr = best.get("rank")
        ladder = best.get("ladder", [])
        if ladder:
            last = ladder[-1]
            primary_cat = last.get("name", "") if isinstance(last, dict) else str(last)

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

    # Merch detection on enrichment data too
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
            primary_bsr, primary_cat,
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
        return {
            "total_products": row[0],
            "oxylabs_products": row[1],
            "with_bsr": row[2],
            "keywords_analyzed": row[3],
        }
