"""Test end-to-end: OpenClaw scraping -> PostgreSQL.

Uruchom z hosta Windows:
    python -m flows.tshirt_scraper.tests.test_e2e_local
    
Lub z kontenera Docker:
    cd /opt/prefect/flows && python -m tshirt_scraper.tests.test_e2e_local
"""
import sys
import os
import json
import time
import subprocess

# Dodaj parent dir do path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# Overwrite config na localhost (nie docker)
os.environ.setdefault("TSHIRT_DB_HOST", "localhost")
os.environ.setdefault("TSHIRT_DB_PORT", "5432")
os.environ.setdefault("TSHIRT_DB_NAME", "tshirt_db")
os.environ.setdefault("TSHIRT_DB_USER", "postgres")
os.environ.setdefault("TSHIRT_DB_PASSWORD", "postgres")
os.environ.setdefault("OPENCLAW_HOST", "clawd")


def test_db_connection():
    """Test 1: Czy baza jest dostępna?"""
    print("\n=== TEST 1: DB Connection ===")
    from tshirt_scraper.db import get_connection, get_product_count
    
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT current_database(), version()")
        db, ver = cur.fetchone()
        print(f"  DB: {db}")
        print(f"  PG: {ver[:50]}")
    
    count = get_product_count()
    print(f"  Products in DB: {count}")
    print("  PASS")
    return True


def test_openclaw_connection():
    """Test 2: Czy OpenClaw odpowiada?"""
    print("\n=== TEST 2: OpenClaw Connection ===")
    from tshirt_scraper.openclaw_client import OpenClawClient
    
    client = OpenClawClient()
    status = client.status()
    print(f"  Profile: {status.get('profile')}")
    print(f"  Running: {status.get('running')}")
    assert status.get("running") == "true", f"Browser not running: {status}"
    print("  PASS")
    return True


def test_scrape_one_keyword():
    """Test 3: Scrape 1 keyword, 1 page."""
    print("\n=== TEST 3: Scrape 1 Keyword (1 page) ===")
    from tshirt_scraper.openclaw_client import OpenClawClient
    
    client = OpenClawClient()
    products = client.search_products("funny cat t-shirt", "com", max_pages=1)
    
    print(f"  Products: {len(products)}")
    assert len(products) >= 10, f"Za malo produktow: {len(products)}"
    
    with_price = sum(1 for p in products if p.price)
    with_rating = sum(1 for p in products if p.rating)
    with_reviews = sum(1 for p in products if p.review_count)
    print(f"  Z cena: {with_price}/{len(products)}")
    print(f"  Z ocena: {with_rating}/{len(products)}")
    print(f"  Z reviews: {with_reviews}/{len(products)}")
    
    for p in products[:3]:
        print(f"    {p.asin} | {p.price or '?':>6} | {p.rating or 0:.1f}* | {p.review_count or 0:>5} rev | {p.title[:45]}")
    
    print("  PASS")
    return products


def test_db_upsert(products):
    """Test 4: Zapis do bazy."""
    print("\n=== TEST 4: DB Upsert ===")
    from tshirt_scraper.db import upsert_products, get_product_count
    
    before = get_product_count("com")
    result = upsert_products(products)
    after = get_product_count("com")
    
    print(f"  Before: {before}")
    print(f"  Inserted: {result['inserted']}, Updated: {result['updated']}")
    print(f"  After: {after}")
    assert after >= before, "Product count decreased!"
    assert result["inserted"] + result["updated"] == len(products), "Not all products processed"
    print("  PASS")
    return True


def test_competition_analysis():
    """Test 5: Analiza konkurencji."""
    print("\n=== TEST 5: Competition Analysis ===")
    from tshirt_scraper.tasks.competition_analyzer import calculate_opportunity
    
    # Low competition niche
    low = calculate_opportunity(500, 80000, 20)
    # High competition
    high = calculate_opportunity(50000, 5000, 500)
    
    print(f"  Low comp: score={low}")
    print(f"  High comp: score={high}")
    assert low > high, f"Low comp ({low}) should score higher than high comp ({high})"
    assert 0 <= low <= 1 and 0 <= high <= 1, "Score out of range"
    print("  PASS")
    return True


def test_bsr_from_product_page():
    """Test 6: BSR z product page."""
    print("\n=== TEST 6: BSR Product Page ===")
    from tshirt_scraper.openclaw_client import OpenClawClient
    
    client = OpenClawClient()
    # Użyj ASIN z pierwszego testu
    bsr = client.get_product_bsr("B0C1ZV787N", "com")
    print(f"  ASIN: B0C1ZV787N")
    print(f"  BSR: {bsr}")
    if bsr and bsr.get("bsr"):
        print(f"  BSR value: {bsr['bsr']}")
        print(f"  Category: {bsr.get('category', 'unknown')}")
        print("  PASS")
    else:
        print("  WARN: No BSR found (may not have BSR)")
    return True


def test_query_results():
    """Test 7: Zapytania analityczne."""
    print("\n=== TEST 7: Analytical Queries ===")
    from tshirt_scraper.db import get_connection
    
    with get_connection() as conn:
        cur = conn.cursor()
        
        # Products per marketplace
        cur.execute("""
            SELECT marketplace, COUNT(*), AVG(price)::numeric(10,2), 
                   AVG(rating)::numeric(3,1), AVG(review_count)::int
            FROM amazon_products
            GROUP BY marketplace
        """)
        rows = cur.fetchall()
        print("  Products per marketplace:")
        for mp, cnt, avg_p, avg_r, avg_rv in rows:
            print(f"    {mp}: {cnt} products, avg price={avg_p}, avg rating={avg_r}, avg reviews={avg_rv}")
        
        # Top rated
        cur.execute("""
            SELECT asin, title, price, rating, review_count
            FROM amazon_products
            WHERE rating IS NOT NULL
            ORDER BY rating DESC, review_count DESC
            LIMIT 5
        """)
        rows = cur.fetchall()
        print("  Top rated:")
        for asin, title, price, rating, reviews in rows:
            print(f"    {asin} | {rating}* | {reviews or 0} rev | {str(title)[:45]}")
    
    print("  PASS")
    return True


def main():
    print("=" * 60)
    print("E2E TEST: Amazon T-Shirt Scraper Pipeline")
    print("=" * 60)
    
    passed = 0
    failed = 0
    
    # Test 1: DB
    try:
        test_db_connection()
        passed += 1
    except Exception as e:
        print(f"  FAIL: {e}")
        failed += 1
        return  # Can't continue without DB
    
    # Test 2: OpenClaw
    try:
        test_openclaw_connection()
        passed += 1
    except Exception as e:
        print(f"  FAIL: {e}")
        failed += 1
        return  # Can't continue without OpenClaw
    
    # Test 3: Scrape
    try:
        products = test_scrape_one_keyword()
        passed += 1
    except Exception as e:
        print(f"  FAIL: {e}")
        failed += 1
        return
    
    # Test 4: DB Upsert
    try:
        test_db_upsert(products)
        passed += 1
    except Exception as e:
        print(f"  FAIL: {e}")
        failed += 1
    
    # Test 5: Competition
    try:
        test_competition_analysis()
        passed += 1
    except Exception as e:
        print(f"  FAIL: {e}")
        failed += 1
    
    # Test 6: BSR
    try:
        test_bsr_from_product_page()
        passed += 1
    except Exception as e:
        print(f"  FAIL: {e}")
        failed += 1
    
    # Test 7: Queries
    try:
        test_query_results()
        passed += 1
    except Exception as e:
        print(f"  FAIL: {e}")
        failed += 1
    
    print(f"\n{'='*60}")
    print(f"RESULTS: {passed} PASSED, {failed} FAILED")
    print(f"{'='*60}")
    
    return failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
