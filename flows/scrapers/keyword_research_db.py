"""DB operations for keyword research scraper.

Tables:
  keyword_research_products — all products found per keyword+sort
  keyword_research_stats    — keyword-level stats (total_results, etc.)
"""
import logging
from contextlib import contextmanager

import psycopg2
import psycopg2.extras
import psycopg2.pool

from .config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

logger = logging.getLogger(__name__)

_pool = None


def _get_pool():
    global _pool
    if _pool is None or _pool.closed:
        _pool = psycopg2.pool.SimpleConnectionPool(
            minconn=1, maxconn=3,
            host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
            user=DB_USER, password=DB_PASSWORD,
        )
        logger.info("DB connection pool created (2-10)")
    return _pool


@contextmanager
def get_conn():
    pool = _get_pool()
    conn = pool.getconn()
    try:
        yield conn
    finally:
        pool.putconn(conn)


def init_keyword_research_tables():
    """Create keyword research tables if they don't exist."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS keyword_research_products (
                    id              SERIAL PRIMARY KEY,
                    asin            TEXT NOT NULL,
                    keyword         TEXT NOT NULL,
                    sort_type       TEXT NOT NULL,  -- 'bestsellers', 'featured', 'newest'
                    page            INTEGER NOT NULL,
                    pos             INTEGER,
                    title           TEXT,
                    brand           TEXT,
                    price           NUMERIC(10,2),
                    price_upper     NUMERIC(10,2),
                    currency        TEXT DEFAULT 'USD',
                    rating          NUMERIC(3,1),
                    reviews_count   INTEGER,
                    sales_volume    TEXT,
                    image_url       TEXT,
                    product_url     TEXT,
                    is_prime        BOOLEAN,
                    is_amazons_choice BOOLEAN DEFAULT FALSE,
                    is_best_seller  BOOLEAN DEFAULT FALSE,
                    is_sponsored    BOOLEAN DEFAULT FALSE,
                    result_type     TEXT DEFAULT 'organic',  -- 'organic', 'paid', 'amazons_choices'
                    scraped_at      TIMESTAMPTZ DEFAULT NOW(),
                    UNIQUE(asin, keyword, sort_type, page)
                );

                CREATE TABLE IF NOT EXISTS keyword_research_stats (
                    id                  SERIAL PRIMARY KEY,
                    keyword             TEXT NOT NULL,
                    total_results_count INTEGER,
                    last_visible_page   INTEGER,
                    bestseller_pages_scraped INTEGER DEFAULT 0,
                    refinements         JSONB,
                    result_types        JSONB,  -- {"organic": 48, "paid": 2, ...}
                    scraped_at          TIMESTAMPTZ DEFAULT NOW(),
                    UNIQUE(keyword, scraped_at)
                );

                CREATE TABLE IF NOT EXISTS keyword_queue (
                    id          SERIAL PRIMARY KEY,
                    keyword     TEXT NOT NULL UNIQUE,
                    status      TEXT NOT NULL DEFAULT 'queued',
                        -- queued → bs_check → auto_approved / pending → approved / rejected
                    total_results INTEGER,
                    checked_at  TIMESTAMPTZ,
                    created_at  TIMESTAMPTZ DEFAULT NOW()
                );

                CREATE INDEX IF NOT EXISTS idx_krp_keyword ON keyword_research_products(keyword);
                CREATE INDEX IF NOT EXISTS idx_krp_asin ON keyword_research_products(asin);
                CREATE INDEX IF NOT EXISTS idx_krp_sort ON keyword_research_products(sort_type);
                CREATE INDEX IF NOT EXISTS idx_krs_keyword ON keyword_research_stats(keyword);
                CREATE INDEX IF NOT EXISTS idx_kq_status ON keyword_queue(status);
            """)
            conn.commit()

            # Migration: add priority + focus_tag to existing keyword_queue
            for col, defn in [
                ("priority", "INTEGER NOT NULL DEFAULT 0"),
                ("focus_tag", "TEXT"),
            ]:
                try:
                    cur.execute(f"ALTER TABLE keyword_queue ADD COLUMN {col} {defn}")
                    conn.commit()
                except Exception:
                    conn.rollback()

            # Create indexes that depend on migrated columns
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_kq_priority ON keyword_queue(priority DESC, created_at ASC);
                CREATE INDEX IF NOT EXISTS idx_kq_focus ON keyword_queue(focus_tag);
            """)
            conn.commit()
    logger.info("Keyword research tables initialized")


def save_search_results(keyword: str, sort_type: str, page: int,
                        products: list[dict], meta: dict):
    """Save search results for a keyword+sort+page combination."""
    if not products:
        return 0

    saved = 0
    with get_conn() as conn:
        with conn.cursor() as cur:
            for p in products:
                try:
                    cur.execute("""
                        INSERT INTO keyword_research_products (
                            asin, keyword, sort_type, page, pos,
                            title, brand, price, price_upper, currency,
                            rating, reviews_count, sales_volume,
                            image_url, product_url,
                            is_prime, is_amazons_choice, is_best_seller,
                            is_sponsored, result_type
                        ) VALUES (
                            %(asin)s, %(keyword)s, %(sort_type)s, %(page)s, %(pos)s,
                            %(title)s, %(brand)s, %(price)s, %(price_upper)s, %(currency)s,
                            %(rating)s, %(reviews_count)s, %(sales_volume)s,
                            %(image_url)s, %(product_url)s,
                            %(is_prime)s, %(is_amazons_choice)s, %(is_best_seller)s,
                            %(is_sponsored)s, %(result_type)s
                        )
                        ON CONFLICT (asin, keyword, sort_type, page) DO UPDATE SET
                            pos = EXCLUDED.pos,
                            title = EXCLUDED.title,
                            price = EXCLUDED.price,
                            rating = EXCLUDED.rating,
                            reviews_count = EXCLUDED.reviews_count,
                            sales_volume = EXCLUDED.sales_volume,
                            is_amazons_choice = EXCLUDED.is_amazons_choice,
                            is_best_seller = EXCLUDED.is_best_seller,
                            is_sponsored = EXCLUDED.is_sponsored,
                            scraped_at = NOW()
                    """, {
                        "asin": p["asin"],
                        "keyword": keyword,
                        "sort_type": sort_type,
                        "page": page,
                        "pos": p.get("pos"),
                        "title": p.get("title", "")[:300],
                        "brand": p.get("brand"),
                        "price": p.get("price"),
                        "price_upper": p.get("price_upper"),
                        "currency": p.get("currency", "USD"),
                        "rating": p.get("rating"),
                        "reviews_count": p.get("reviews_count"),
                        "sales_volume": p.get("sales_volume"),
                        "image_url": p.get("url_image"),
                        "product_url": p.get("url"),
                        "is_prime": p.get("is_prime"),
                        "is_amazons_choice": p.get("is_amazons_choice", False),
                        "is_best_seller": p.get("best_seller", False),
                        "is_sponsored": p.get("is_sponsored", False),
                        "result_type": p.get("result_type", "organic"),
                    })
                    saved += 1
                except Exception as e:
                    logger.warning(f"Failed to save {p.get('asin')}: {e}")
            conn.commit()

    logger.info(f"Saved {saved}/{len(products)} products for '{keyword}' {sort_type} p{page}")
    return saved


def save_keyword_stats(keyword: str, total_results: int, last_visible_page: int,
                       bestseller_pages: int, refinements: dict = None,
                       result_types: dict = None):
    """Save keyword-level stats."""
    import json
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO keyword_research_stats (
                    keyword, total_results_count, last_visible_page,
                    bestseller_pages_scraped, refinements, result_types
                ) VALUES (%s, %s, %s, %s, %s, %s)
            """, (
                keyword, total_results, last_visible_page,
                bestseller_pages,
                json.dumps(refinements) if refinements else None,
                json.dumps(result_types) if result_types else None,
            ))
            conn.commit()
    logger.info(f"Stats saved for '{keyword}': {total_results} results, {last_visible_page} pages")


# ── Keyword Queue ──

def enqueue_keywords(keywords: list[str]) -> int:
    """Add keywords to queue. Returns count of newly added."""
    added = 0
    with get_conn() as conn:
        with conn.cursor() as cur:
            for kw in keywords:
                try:
                    cur.execute("""
                        INSERT INTO keyword_queue (keyword) VALUES (%s)
                        ON CONFLICT (keyword) DO NOTHING
                    """, (kw,))
                    if cur.rowcount > 0:
                        added += 1
                except Exception as e:
                    logger.warning(f"Failed to enqueue '{kw}': {e}")
            conn.commit()
    logger.info(f"Enqueued {added}/{len(keywords)} keywords")
    return added


def get_queued_keywords(status: str = "queued") -> list[dict]:
    """Get keywords with given status."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT id, keyword, status, total_results, priority, focus_tag,
                       checked_at, created_at
                FROM keyword_queue
                WHERE status = %s
                ORDER BY priority DESC, created_at ASC
            """, (status,))
            return cur.fetchall()


def get_all_queue() -> list[dict]:
    """Get entire keyword queue."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT id, keyword, status, total_results, priority, focus_tag,
                       checked_at, created_at
                FROM keyword_queue
                ORDER BY
                    priority DESC,
                    CASE status
                        WHEN 'queued' THEN 0
                        WHEN 'bs_check' THEN 1
                        WHEN 'pending' THEN 2
                        WHEN 'approved' THEN 3
                        WHEN 'auto_approved' THEN 4
                        WHEN 'rejected' THEN 5
                    END,
                    created_at ASC
            """)
            return cur.fetchall()


def update_keyword_status(keyword: str, status: str, total_results: int = None):
    """Update keyword queue status."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            if total_results is not None:
                cur.execute("""
                    UPDATE keyword_queue
                    SET status = %s, total_results = %s, checked_at = NOW()
                    WHERE keyword = %s
                """, (status, total_results, keyword))
            else:
                cur.execute("""
                    UPDATE keyword_queue SET status = %s WHERE keyword = %s
                """, (status, keyword))
            conn.commit()


def get_next_keywords_to_process() -> list[str]:
    """Get keywords ready for full scraping (auto_approved + approved).
    Ordered by priority (highest first), then approved before auto_approved, then FIFO.
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT keyword FROM keyword_queue
                WHERE status IN ('auto_approved', 'approved')
                ORDER BY
                    priority DESC,
                    CASE status WHEN 'approved' THEN 0 ELSE 1 END,
                    created_at ASC
            """)
            return [r[0] for r in cur.fetchall()]


def set_keyword_priority(keyword_pattern: str, priority: int, focus_tag: str = None):
    """Set priority and optional focus_tag for keywords matching pattern.
    Use SQL ILIKE pattern (% for wildcard).
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            if focus_tag is not None:
                cur.execute("""
                    UPDATE keyword_queue
                    SET priority = %s, focus_tag = %s
                    WHERE keyword ILIKE %s
                """, (priority, focus_tag, keyword_pattern))
            else:
                cur.execute("""
                    UPDATE keyword_queue
                    SET priority = %s
                    WHERE keyword ILIKE %s
                """, (priority, keyword_pattern))
            updated = cur.rowcount
            conn.commit()
    logger.info(f"Set priority={priority} tag={focus_tag} for {updated} keywords matching '{keyword_pattern}'")
    return updated


def update_workflow_progress(workflow: str, **kwargs):
    """Update workflow_progress for live dashboard tracking."""
    import json
    sets = ["updated_at = NOW()"]
    params = []
    for key in ("status", "current_keyword", "current_step", "progress_pct",
                "items_done", "items_total", "cycle", "started_at"):
        if key in kwargs:
            sets.append(f"{key} = %s")
            params.append(kwargs[key])
    if "details" in kwargs:
        sets.append("details = %s")
        params.append(json.dumps(kwargs["details"]))

    params.append(workflow)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE workflow_progress SET {', '.join(sets)} WHERE workflow = %s",
                params,
            )
            conn.commit()
