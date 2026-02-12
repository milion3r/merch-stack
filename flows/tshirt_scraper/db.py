"""Klient PostgreSQL dla T-Shirt Scraper."""
import json
import psycopg2
from psycopg2.extras import execute_values
from datetime import date, datetime
from typing import Optional
from contextlib import contextmanager

from .config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD
from .models import Product, KeywordCompetition, BSRSnapshot, NicheScore


@contextmanager
def get_connection():
    """Context manager dla połączenia z bazą."""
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


def upsert_products(products: list[Product]) -> dict:
    """Wstaw lub zaktualizuj produkty. Zwraca stats."""
    if not products:
        return {"inserted": 0, "updated": 0}

    inserted = 0
    updated = 0

    with get_connection() as conn:
        cur = conn.cursor()
        for p in products:
            today = date.today().isoformat()
            price_entry = json.dumps({"date": today, "price": p.price})
            bsr_entry = json.dumps({"date": today, "bsr": p.bsr_overall})
            keywords_json = json.dumps(p.keywords)

            cur.execute("""
                INSERT INTO amazon_products 
                    (asin, marketplace, title, image_url, product_url,
                     price, currency, price_history, rating, review_count,
                     bsr_overall, bsr_category, bsr_rank, bsr_history,
                     date_added, source, keywords, first_seen_at, last_updated_at,
                     date_first_available, bought_past_month, is_merch_by_amazon,
                     seller, brand, discovery_source)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb, NOW(), NOW(),
                        %s, %s, %s, %s, %s, %s)
                ON CONFLICT (asin, marketplace) DO UPDATE SET
                    title = EXCLUDED.title,
                    price = EXCLUDED.price,
                    price_history = amazon_products.price_history || %s::jsonb,
                    rating = COALESCE(EXCLUDED.rating, amazon_products.rating),
                    review_count = COALESCE(EXCLUDED.review_count, amazon_products.review_count),
                    bsr_overall = COALESCE(EXCLUDED.bsr_overall, amazon_products.bsr_overall),
                    bsr_category = COALESCE(EXCLUDED.bsr_category, amazon_products.bsr_category),
                    bsr_history = CASE 
                        WHEN EXCLUDED.bsr_overall IS NOT NULL 
                        THEN amazon_products.bsr_history || %s::jsonb
                        ELSE amazon_products.bsr_history
                    END,
                    source = EXCLUDED.source,
                    keywords = (
                        SELECT jsonb_agg(DISTINCT val) 
                        FROM jsonb_array_elements(amazon_products.keywords || EXCLUDED.keywords) val
                    ),
                    date_first_available = COALESCE(EXCLUDED.date_first_available, amazon_products.date_first_available),
                    bought_past_month = COALESCE(EXCLUDED.bought_past_month, amazon_products.bought_past_month),
                    is_merch_by_amazon = EXCLUDED.is_merch_by_amazon OR amazon_products.is_merch_by_amazon,
                    seller = COALESCE(EXCLUDED.seller, amazon_products.seller),
                    brand = COALESCE(EXCLUDED.brand, amazon_products.brand),
                    discovery_source = COALESCE(EXCLUDED.discovery_source, amazon_products.discovery_source),
                    last_updated_at = NOW()
                RETURNING (xmax = 0) as is_insert
            """, (
                p.asin, p.marketplace, p.title, p.image_url, p.product_url,
                p.price, p.currency,
                json.dumps([{"date": today, "price": p.price}]),
                p.rating, p.review_count,
                p.bsr_overall, p.bsr_category, p.bsr_rank,
                json.dumps([{"date": today, "bsr": p.bsr_overall}]),
                p.date_added, p.source, keywords_json,
                p.date_first_available, p.bought_past_month, p.is_merch_by_amazon,
                p.seller, p.brand, p.discovery_source,
                price_entry, bsr_entry,
            ))
            row = cur.fetchone()
            if row and row[0]:
                inserted += 1
            else:
                updated += 1

    return {"inserted": inserted, "updated": updated}


def upsert_keyword_competition(kc: KeywordCompetition) -> None:
    """Wstaw lub zaktualizuj analizę konkurencji."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO keyword_competition 
                (keyword, marketplace, total_results, page1_avg_bsr, page1_min_bsr,
                 page1_avg_reviews, opportunity_score, source_asins, analyzed_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (keyword, marketplace) DO UPDATE SET
                total_results = EXCLUDED.total_results,
                page1_avg_bsr = EXCLUDED.page1_avg_bsr,
                page1_min_bsr = EXCLUDED.page1_min_bsr,
                page1_avg_reviews = EXCLUDED.page1_avg_reviews,
                opportunity_score = EXCLUDED.opportunity_score,
                source_asins = EXCLUDED.source_asins,
                analyzed_at = NOW()
        """, (
            kc.keyword, kc.marketplace, kc.total_results,
            kc.page1_avg_bsr, kc.page1_min_bsr, kc.page1_avg_reviews,
            kc.opportunity_score, kc.source_asins,
        ))


def insert_bsr_snapshots(snapshots: list[BSRSnapshot]) -> int:
    """Wstaw dzienne snapshoty BSR. Zwraca liczbę wstawionych."""
    if not snapshots:
        return 0

    with get_connection() as conn:
        cur = conn.cursor()
        values = [
            (s.asin, s.marketplace, s.bsr, s.price, s.snapshot_date)
            for s in snapshots
        ]
        execute_values(cur, """
            INSERT INTO bsr_daily_snapshots (asin, marketplace, bsr, price, snapshot_date)
            VALUES %s
            ON CONFLICT (asin, marketplace, snapshot_date) DO UPDATE SET
                bsr = EXCLUDED.bsr,
                price = EXCLUDED.price
        """, values)
        return len(values)


def upsert_niche_score(ns: NicheScore) -> None:
    """Wstaw lub zaktualizuj ocenę niszy."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO niche_scores 
                (niche, marketplace, avg_bsr, product_count, saturation,
                 opportunity, top_keywords, calculated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, NOW())
            ON CONFLICT (niche, marketplace) DO UPDATE SET
                avg_bsr = EXCLUDED.avg_bsr,
                product_count = EXCLUDED.product_count,
                saturation = EXCLUDED.saturation,
                opportunity = EXCLUDED.opportunity,
                top_keywords = EXCLUDED.top_keywords,
                calculated_at = NOW()
        """, (
            ns.niche, ns.marketplace, ns.avg_bsr, ns.product_count,
            ns.saturation, ns.opportunity, json.dumps(ns.top_keywords),
        ))


def log_scrape_run(run_type: str, **kwargs) -> int:
    """Loguj start runu. Zwraca ID."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO scrape_runs (run_type, marketplace, keywords_count, source, status)
            VALUES (%s, %s, %s, %s, 'running')
            RETURNING id
        """, (run_type, kwargs.get("marketplace"), kwargs.get("keywords_count", 0), kwargs.get("source")))
        return cur.fetchone()[0]


def finish_scrape_run(run_id: int, products_found: int = 0, products_with_bsr: int = 0,
                      duration_seconds: int = 0, status: str = "completed", error: str = None):
    """Zakończ run scrapowania."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            UPDATE scrape_runs SET
                products_found = %s, products_with_bsr = %s,
                duration_seconds = %s, status = %s, error_message = %s,
                finished_at = NOW()
            WHERE id = %s
        """, (products_found, products_with_bsr, duration_seconds, status, error, run_id))


def get_product_count(marketplace: str = None) -> int:
    """Policz produkty."""
    with get_connection() as conn:
        cur = conn.cursor()
        if marketplace:
            cur.execute("SELECT COUNT(*) FROM amazon_products WHERE marketplace = %s", (marketplace,))
        else:
            cur.execute("SELECT COUNT(*) FROM amazon_products")
        return cur.fetchone()[0]


def get_products_for_bsr_update(marketplace: str, limit: int = 500) -> list[dict]:
    """Pobierz produkty do aktualizacji BSR."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT asin, marketplace, product_url 
            FROM amazon_products 
            WHERE marketplace = %s
            ORDER BY last_updated_at ASC
            LIMIT %s
        """, (marketplace, limit))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
