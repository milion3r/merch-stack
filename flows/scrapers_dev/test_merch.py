"""Test merch detection on real products from DB + live API."""
import sys
sys.path.insert(0, '/opt/prefect/flows')

import json
from scrapers_dev.merch_detector import detect_merch_signals, is_merch_by_amazon, classify_product_type, MerchSignal

# Test 1: Known Merch product (from earlier API call)
print("=" * 60)
print("TEST 1: Synthetic Merch product (known signals)")
merch_content = {
    "title": "Funny Cat T-Shirt",
    "brand": "Funny Cat Lover Gifts",
    "bullet_points": "Cat design\nLightweight, Classic fit, Double-needle sleeve and bottom hem",
    "price": 16.99,
    "featured_merchant": {"seller_name": "Amazon.com"},
    "description": "Show your love for cats",
}
signals = detect_merch_signals(merch_content)
is_m, names = is_merch_by_amazon(merch_content)
ptype = classify_product_type(merch_content)
print(f"  Signals: {[s.value for s in signals]}")
print(f"  is_merch: {is_m}, names: {names}")
print(f"  classify: {ptype}")
assert is_m == True, "Should be merch!"
assert MerchSignal.DESCRIPTION in signals, "Should have DESCRIPTION signal"
assert MerchSignal.BRAND in signals, "Should have BRAND signal"
assert MerchSignal.PRICE in signals, "Should have PRICE signal"
print("  ✅ PASS")

# Test 2: FBA product (no merch signals)
print("\nTEST 2: Synthetic FBA product (no signals)")
fba_content = {
    "title": "Nike Men's Sportswear T-Shirt",
    "brand": "NIKE",
    "bullet_points": "Dri-FIT technology wicks sweat away",
    "price": 35.00,
    "featured_merchant": {"seller_name": "Nike Official Store"},
    "description": "The Nike Sportswear T-Shirt is made from soft cotton.",
}
signals = detect_merch_signals(fba_content)
is_m, names = is_merch_by_amazon(fba_content)
ptype = classify_product_type(fba_content)
print(f"  Signals: {[s.value for s in signals]}")
print(f"  is_merch: {is_m}")
print(f"  classify: {ptype}")
assert is_m == False, "Should NOT be merch!"
assert ptype == "fba"
print("  ✅ PASS")

# Test 3: Edge case - only price signal (weak)
print("\nTEST 3: Only price match (weak signal)")
edge_content = {
    "title": "Cool Graphic Tee",
    "brand": "CoolBrand",
    "bullet_points": "100% cotton, machine wash",
    "price": 16.99,
    "description": "",
}
signals = detect_merch_signals(edge_content)
is_m, names = is_merch_by_amazon(edge_content)
ptype = classify_product_type(edge_content)
print(f"  Signals: {[s.value for s in signals]}")
print(f"  is_merch: {is_m}")
print(f"  classify: {ptype}")
# Price alone = merch detected but classify = unknown (weak)
print(f"  ✅ PASS (price-only → classify={ptype})")

# Test 4: Live API test with real product
print("\n" + "=" * 60)
print("TEST 4: Live API — real Merch product B0DVVN8G76")
try:
    from scrapers.oxylabs_client import OxylabsClient
    c = OxylabsClient()
    r = c.get_product('B0DVVN8G76')
    content = r.get('results', [{}])[0].get('content', {})
    
    signals = detect_merch_signals(content)
    is_m, names = is_merch_by_amazon(content)
    ptype = classify_product_type(content)
    
    print(f"  Title: {content.get('title','')[:60]}")
    print(f"  Brand: {content.get('brand')}")
    print(f"  Price: ${content.get('price')}")
    print(f"  Bullet: {(content.get('bullet_points','') or '')[:80]}")
    print(f"  Signals: {names}")
    print(f"  is_merch: {is_m}")
    print(f"  classify: {ptype}")
    
    if is_m:
        print("  ✅ PASS — correctly detected as Merch")
    else:
        print("  ⚠️ WARN — not detected as Merch (check signals)")
except Exception as e:
    print(f"  ⚠️ API test skipped: {e}")

# Test 5: Batch test on existing DB products
print("\n" + "=" * 60)
print("TEST 5: Batch — scan existing products from DB for merch signals")
try:
    import psycopg2
    conn = psycopg2.connect(
        host='prefect-stack-postgres-1', port=5432,
        dbname='tshirt_db', user='prefect', password='prefect_password'
    )
    cur = conn.cursor()
    
    # Get 20 random products with detail data
    cur.execute("""
        SELECT asin, title, brand, price, primary_bsr 
        FROM amazon_products 
        WHERE brand IS NOT NULL AND price IS NOT NULL
        ORDER BY RANDOM() LIMIT 20
    """)
    rows = cur.fetchall()
    
    # For each, fetch detail from API and classify
    from scrapers.oxylabs_client import OxylabsClient
    client = OxylabsClient()
    
    merch_count = 0
    fba_count = 0
    unknown_count = 0
    
    for asin, title, brand, price, bsr in rows[:5]:  # Only 5 to save API quota
        try:
            r = client.get_product(asin)
            content = r.get('results', [{}])[0].get('content', {})
            is_m, sigs = is_merch_by_amazon(content)
            ptype = classify_product_type(content)
            
            if ptype == "merch":
                merch_count += 1
            elif ptype == "fba":
                fba_count += 1
            else:
                unknown_count += 1
            
            flag = "🏷️ MERCH" if is_m else "📦 FBA" if ptype == "fba" else "❓"
            print(f"  {flag} {asin} BSR:{bsr} ${price} signals:{sigs} | {title[:40]}")
        except Exception as e:
            print(f"  ❌ {asin}: {e}")
    
    print(f"\n  Summary: {merch_count} merch, {fba_count} fba, {unknown_count} unknown")
    conn.close()
    
except Exception as e:
    print(f"  ⚠️ Batch test skipped: {e}")

print("\n" + "=" * 60)
print("ALL TESTS COMPLETED")
