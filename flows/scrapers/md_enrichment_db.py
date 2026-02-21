"""DB operations for MD enrichment pipeline.

Tables:
  keyword_products_enriched — products that passed MD/Oxylabs BSR check
  (also adds md_analyzed column to keyword_research_products for :5557 marking)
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
        logger.info("MD enrichment DB pool created (2-10)")
    return _pool


@contextmanager
def get_conn():
    pool = _get_pool()
    conn = pool.getconn()
    try:
        yield conn
    finally:
        pool.putconn(conn)


def init_enrichment_tables():
    """Create enrichment table + add md_analyzed to source table."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS keyword_products_enriched (
                    id              SERIAL PRIMARY KEY,
                    asin            TEXT NOT NULL,
                    keyword         TEXT NOT NULL,
                    title           TEXT,
                    brand           TEXT,
                    price           NUMERIC(10,2),
                    image_url       TEXT,
                    rating          NUMERIC(3,1),
                    reviews_count   INTEGER,
                    pos             INTEGER,
                    -- MD data
                    md_found        BOOLEAN DEFAULT FALSE,
                    md_bsr          INTEGER,
                    md_price        NUMERIC(10,2),
                    md_sales        INTEGER,
                    md_data_points  INTEGER DEFAULT 0,
                    md_newest_date  TEXT,
                    md_oldest_date  TEXT,
                    md_history      JSONB,
                    -- Oxylabs fallback data (when MD not found or stale)
                    ox_bsr          INTEGER,
                    ox_bsr_category TEXT,
                    ox_price        NUMERIC(10,2),
                    ox_sales_volume TEXT,
                    -- Source info
                    data_source     TEXT DEFAULT 'md',  -- 'md' or 'oxylabs'
                    enriched_at     TIMESTAMPTZ DEFAULT NOW(),
                    UNIQUE(asin, keyword)
                );

                CREATE INDEX IF NOT EXISTS idx_kpe_keyword
                    ON keyword_products_enriched(keyword);
                CREATE INDEX IF NOT EXISTS idx_kpe_asin
                    ON keyword_products_enriched(asin);
                CREATE INDEX IF NOT EXISTS idx_kpe_bsr
                    ON keyword_products_enriched(md_bsr);
            """)

            # Add md_analyzed column to source table if missing
            # Use lock_timeout to avoid hanging when scraper holds locks on the table
            try:
                cur.execute("SET lock_timeout = '3s'")
                cur.execute("ALTER TABLE keyword_research_products ADD COLUMN IF NOT EXISTS md_analyzed BOOLEAN DEFAULT FALSE")
                cur.execute("SET lock_timeout = '0'")
            except Exception:
                conn.rollback()
                logger.info("md_analyzed column already exists or lock timeout — skipping ALTER TABLE")
            conn.commit()
    logger.info("Enrichment tables initialized")


def get_bestseller_products_for_keyword(keyword: str) -> list[dict]:
    """Get bestseller products for a keyword, ordered by pos, not yet analyzed."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT DISTINCT ON (asin) asin, title, brand, price, image_url,
                       rating, reviews_count, pos, keyword
                FROM keyword_research_products
                WHERE keyword = %s
                  AND sort_type = 'bestsellers'
                  AND (md_analyzed IS NULL OR md_analyzed = FALSE)
                ORDER BY asin, pos
            """, (keyword,))
            rows = cur.fetchall()
    # Sort by lowest pos
    rows.sort(key=lambda r: r["pos"] or 9999)
    return [dict(r) for r in rows]


_NON_APPAREL_BLOCKLIST = [
    "decorations", "decor", "stickers", "labels", "postcards", "poster",
    "mug", "mugs", "cup", "cups", "tumbler", "candle", "ornament",
    "figurine", "banner", "tablecloth", "napkin", "coaster", "magnet",
    "keychain", "earring", "necklace", "bracelet", "rug", "carpet",
    "curtain", "towel", "blanket", "pillow case", "pillowcase",
    "phone case", "popsocket", "tote bag", "shower curtain",
    "wall art", "canvas", "tapestry", "bedding", "comforter",
    "sleeper gown", "bodysuit", "diaper", "bib",
]


def _is_tshirt_keyword(keyword: str) -> bool:
    kw = keyword.lower()
    for blocked in _NON_APPAREL_BLOCKLIST:
        if blocked in kw:
            return False
    return True


def get_all_keywords_ordered(reverse: bool = False) -> list[str]:
    """Get t-shirt keywords ordered alphabetically.

    Filters out non-apparel keywords (decorations, mugs, stickers etc).
    Args:
        reverse: if True, order Z→A (cloud runner) to avoid overlap with local (A→Z).
    """
    direction = "DESC" if reverse else "ASC"
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(f"""
                SELECT DISTINCT keyword
                FROM keyword_research_stats
                ORDER BY keyword {direction}
            """)
            all_kw = [r[0] for r in cur.fetchall()]
    filtered = [kw for kw in all_kw if _is_tshirt_keyword(kw)]
    logger.info(f"Keywords: {len(filtered)} t-shirt (filtered {len(all_kw)-len(filtered)} non-apparel)")
    return filtered


def try_claim_keyword(keyword: str, runner_id: str) -> bool:
    """Atomically claim a keyword for processing. Returns True if claimed.

    Uses keyword_enrichment_locks table with ON CONFLICT to prevent
    two runners (local vs cloud) from processing the same keyword.
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            try:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS keyword_enrichment_locks (
                        keyword TEXT PRIMARY KEY,
                        runner_id TEXT NOT NULL,
                        claimed_at TIMESTAMPTZ DEFAULT NOW(),
                        completed_at TIMESTAMPTZ
                    )
                """)
                conn.commit()
            except Exception:
                conn.rollback()

            try:
                cur.execute("""
                    INSERT INTO keyword_enrichment_locks (keyword, runner_id)
                    VALUES (%s, %s)
                    ON CONFLICT (keyword) DO NOTHING
                """, (keyword, runner_id))
                conn.commit()
                return cur.rowcount > 0
            except Exception as e:
                conn.rollback()
                logger.warning(f"Claim failed for '{keyword}': {e}")
                return False


def release_keyword_lock(keyword: str, runner_id: str):
    """Mark keyword as completed in the lock table."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            try:
                cur.execute("""
                    UPDATE keyword_enrichment_locks
                    SET completed_at = NOW()
                    WHERE keyword = %s AND runner_id = %s
                """, (keyword, runner_id))
                conn.commit()
            except Exception:
                conn.rollback()


def save_enriched_product(product: dict):
    """Save enriched product to keyword_products_enriched."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO keyword_products_enriched (
                    asin, keyword, title, brand, price, image_url,
                    rating, reviews_count, pos,
                    md_found, md_bsr, md_price, md_sales,
                    md_data_points, md_newest_date, md_oldest_date, md_history,
                    ox_bsr, ox_bsr_category, ox_price, ox_sales_volume,
                    data_source
                ) VALUES (
                    %(asin)s, %(keyword)s, %(title)s, %(brand)s, %(price)s, %(image_url)s,
                    %(rating)s, %(reviews_count)s, %(pos)s,
                    %(md_found)s, %(md_bsr)s, %(md_price)s, %(md_sales)s,
                    %(md_data_points)s, %(md_newest_date)s, %(md_oldest_date)s,
                    %(md_history)s,
                    %(ox_bsr)s, %(ox_bsr_category)s, %(ox_price)s, %(ox_sales_volume)s,
                    %(data_source)s
                )
                ON CONFLICT (asin, keyword) DO UPDATE SET
                    md_found = EXCLUDED.md_found,
                    md_bsr = EXCLUDED.md_bsr,
                    md_price = EXCLUDED.md_price,
                    md_sales = EXCLUDED.md_sales,
                    md_data_points = EXCLUDED.md_data_points,
                    md_newest_date = EXCLUDED.md_newest_date,
                    md_oldest_date = EXCLUDED.md_oldest_date,
                    md_history = EXCLUDED.md_history,
                    ox_bsr = EXCLUDED.ox_bsr,
                    ox_bsr_category = EXCLUDED.ox_bsr_category,
                    ox_price = EXCLUDED.ox_price,
                    ox_sales_volume = EXCLUDED.ox_sales_volume,
                    data_source = EXCLUDED.data_source,
                    enriched_at = NOW()
            """, product)
            conn.commit()


def mark_analyzed(asin: str, keyword: str):
    """Mark product as MD analyzed in source table."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE keyword_research_products
                SET md_analyzed = TRUE
                WHERE asin = %s AND keyword = %s
            """, (asin, keyword))
            conn.commit()


def mark_keyword_analyzed(keyword: str):
    """Mark all bestseller products for keyword as analyzed."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE keyword_research_products
                SET md_analyzed = TRUE
                WHERE keyword = %s AND sort_type = 'bestsellers'
            """, (keyword,))
            conn.commit()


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
