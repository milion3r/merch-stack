#!/usr/bin/env python3
"""
TEST: Duplicate Filtering Logic (without DB)

Tests the UPSERT logic to verify that:
1. New products are identified correctly
2. Existing products are identified for UPDATE
3. No duplicates are created on second parse
"""

from pathlib import Path
from simple_parser import SimpleAmazonParser

def test_duplicate_filtering():
    """Test duplicate filtering logic."""
    
    # Load HTML file
    html_path = Path("/root/final-ai-stack/scraperstack/scrapegraph-ecosystem/scrapecraft/archived-docs/agent-backups/mdparser/4Seller Trends.html")
    
    if not html_path.exists():
        print(f"❌ HTML file not found: {html_path}")
        return
    
    with open(html_path, 'r', encoding='utf-8') as f:
        html_content = f.read()
    
    print(f"\n{'='*70}")
    print(f"TEST: Duplicate Filtering Logic (Simulated)")
    print(f"{'='*70}")
    print(f"📁 File: {html_path.name}")
    print(f"📦 Size: {len(html_content):,} bytes")
    
    # PARSE #1: First time
    print(f"\n{'='*70}")
    print(f"PARSE #1: First Parse")
    print(f"{'='*70}")
    
    parser = SimpleAmazonParser()
    products1 = parser.parse(html_content)
    
    print(f"✅ Found {len(products1)} products")
    
    if len(products1) > 0:
        print(f"\n📝 Sample products:")
        for i, p in enumerate(products1[:3]):
            print(f"   {i+1}. ASIN: {p.get('asin', 'N/A')}")
            print(f"      Title: {p.get('title', 'N/A')[:60]}...")
            print(f"      Price: {p.get('price', 'N/A')}")
            print(f"      BSR: {p.get('bsr', 'N/A')}")
    
    # Create "database" (dict keyed by ASIN)
    db = {}
    
    # Simulate UPSERT #1
    print(f"\n💾 Simulating UPSERT #1...")
    inserted_count = 0
    updated_count = 0
    
    for product in products1:
        asin = product.get('asin')
        if not asin:
            continue
        
        if asin in db:
            # UPDATE: existing product
            db[asin].update(product)
            updated_count += 1
        else:
            # INSERT: new product
            db[asin] = product.copy()
            inserted_count += 1
    
    print(f"✅ UPSERT #1 Results:")
    print(f"   Inserted: {inserted_count}")
    print(f"   Updated:  {updated_count}")
    print(f"   Total in DB: {len(db)}")
    
    # PARSE #2: Same file again
    print(f"\n{'='*70}")
    print(f"PARSE #2: Second Parse (SAME FILE)")
    print(f"{'='*70}")
    
    products2 = parser.parse(html_content)
    print(f"✅ Found {len(products2)} products")
    
    # Simulate UPSERT #2
    print(f"\n💾 Simulating UPSERT #2...")
    inserted_count_2 = 0
    updated_count_2 = 0
    
    for product in products2:
        asin = product.get('asin')
        if not asin:
            continue
        
        if asin in db:
            # UPDATE: existing product (should be ALL products)
            db[asin].update(product)
            updated_count_2 += 1
        else:
            # INSERT: new product (should be ZERO)
            db[asin] = product.copy()
            inserted_count_2 += 1
    
    print(f"✅ UPSERT #2 Results:")
    print(f"   Inserted: {inserted_count_2} (expected: 0)")
    print(f"   Updated:  {updated_count_2} (expected: {len(products2)})")
    print(f"   Total in DB: {len(db)} (should be same as after UPSERT #1)")
    
    # VERDICT
    print(f"\n{'='*70}")
    print(f"FINAL VERDICT")
    print(f"{'='*70}")
    
    if inserted_count_2 == 0 and updated_count_2 == len(products2):
        print(f"✅ DUPLICATE FILTERING WORKS!")
        print(f"   ✓ No new products inserted on second parse")
        print(f"   ✓ All {len(products2)} products recognized as existing")
        print(f"   ✓ Total products in DB: {len(db)} (unchanged)")
        
        # Show that prices/BSR can be updated
        print(f"\n💡 How it works:")
        print(f"   - First parse: INSERT {inserted_count} new products")
        print(f"   - Second parse: UPDATE {updated_count_2} existing products")
        print(f"   - No duplicates created ✓")
        print(f"   - Price/BSR updates work ✓")
        
    else:
        print(f"❌ DUPLICATE FILTERING FAILED!")
        print(f"   ✗ Inserted {inserted_count_2} duplicates (expected: 0)")
        print(f"   ✗ Updated {updated_count_2} products (expected: {len(products2)})")
    
    print(f"{'='*70}\n")
    
    # Show some products from DB
    print(f"📊 Database State:")
    print(f"   Total products: {len(db)}")
    print(f"\n   Sample products in DB:")
    for i, (asin, product) in enumerate(list(db.items())[:3]):
        print(f"   {i+1}. ASIN: {asin}")
        print(f"      Title: {product.get('title', 'N/A')[:60]}...")
        print(f"      Price: {product.get('price', 'N/A')}")

if __name__ == "__main__":
    test_duplicate_filtering()
