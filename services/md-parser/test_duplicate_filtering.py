#!/usr/bin/env python3
"""
Test duplicate filtering: Parse HTML twice, verify no duplicates added.
"""
import sys
import asyncio
from pathlib import Path
from simple_parser import SimpleAmazonParser
from supabase_client import SupabaseClient

async def test_duplicate_filtering():
    """Test that parsing same HTML twice doesn't create duplicates."""
    
    # Initialize Supabase client
    supabase_url = "https://mlqltnfqzjovjwpvjpbi.supabase.co"
    supabase_key = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im1scWx0bmZxempvdmp3cHZqcGJpIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NTUzMDk3NjAsImV4cCI6MjA3MDg4NTc2MH0.7x7_FbMnaeIw3--e9cPiQZel_ptcthBeL7LjO-Tq1Fk"
    
    client = SupabaseClient(supabase_url, supabase_key)
    
    # Check if table exists
    try:
        result = client.client.table("amazon_products").select("id", count="exact").limit(1).execute()
        print(f"✅ Table 'amazon_products' exists")
    except Exception as e:
        print(f"❌ Table 'amazon_products' doesn't exist!")
        print(f"   Error: {e}")
        print(f"\n📝 Please create the table manually in Supabase UI:")
        print(f"   1. Go to: https://mlqltnfqzjovjwpvjpbi.supabase.co")
        print(f"   2. Table Editor → New Table")
        print(f"   3. Name: amazon_products")
        print(f"   4. Columns: id, asin (unique), title, price, bsr, image_url, source_url, parser_version, created_at, updated_at")
        return
    
    # Load HTML file
    html_path = Path("/root/final-ai-stack/scraperstack/scrapegraph-ecosystem/scrapecraft/archived-docs/agent-backups/mdparser/4Seller Trends.html")
    
    if not html_path.exists():
        print(f"❌ HTML file not found: {html_path}")
        return
    
    with open(html_path, 'r', encoding='utf-8') as f:
        html_content = f.read()
    
    print(f"\n{'='*60}")
    print(f"TEST: Duplicate Filtering")
    print(f"{'='*60}")
    print(f"📁 File: {html_path.name}")
    print(f"📦 Size: {len(html_content):,} bytes")
    
    # Count products BEFORE first parse
    before_first = client.client.table("amazon_products").select("id", count="exact").execute()
    print(f"\n📊 Products in DB BEFORE first parse: {before_first.count}")
    
    # FIRST PARSE
    print(f"\n{'='*60}")
    print(f"PARSE #1: First time")
    print(f"{'='*60}")
    
    parser = SimpleAmazonParser()
    products1 = parser.parse(html_content)
    print(f"✅ Found {len(products1)} products in HTML")
    
    if len(products1) > 0:
        print(f"📝 First product: {products1[0].get('title', 'N/A')[:50]}...")
        print(f"   ASIN: {products1[0].get('asin', 'N/A')}")
        print(f"   Price: {products1[0].get('price', 'N/A')}")
        print(f"   BSR: {products1[0].get('bsr', 'N/A')}")
    
    # Save to Supabase
    result1 = await client.upsert_products(
        table_name="amazon_products",
        products=products1,
        batch_size=100
    )
    
    print(f"\n✅ PARSE #1 Results:")
    print(f"   Total:    {result1['total']}")
    print(f"   Inserted: {result1['inserted']}")
    print(f"   Updated:  {result1['updated']}")
    print(f"   Failed:   {result1['failed']}")
    
    # Count products AFTER first parse
    after_first = client.client.table("amazon_products").select("id", count="exact").execute()
    print(f"\n📊 Products in DB AFTER first parse: {after_first.count}")
    print(f"📈 Growth: +{after_first.count - before_first.count} products")
    
    # SECOND PARSE (same file)
    print(f"\n{'='*60}")
    print(f"PARSE #2: Second time (SAME FILE)")
    print(f"{'='*60}")
    
    products2 = parser.parse(html_content)
    print(f"✅ Found {len(products2)} products in HTML")
    
    # Save to Supabase again
    result2 = await client.upsert_products(
        table_name="amazon_products",
        products=products2,
        batch_size=100
    )
    
    print(f"\n✅ PARSE #2 Results:")
    print(f"   Total:    {result2['total']}")
    print(f"   Inserted: {result2['inserted']} (expected: 0)")
    print(f"   Updated:  {result2['updated']} (expected: {len(products2)})")
    print(f"   Failed:   {result2['failed']}")
    
    # Count products AFTER second parse
    after_second = client.client.table("amazon_products").select("id", count="exact").execute()
    print(f"\n📊 Products in DB AFTER second parse: {after_second.count}")
    print(f"📈 Growth: +{after_second.count - after_first.count} products")
    
    # VERDICT
    print(f"\n{'='*60}")
    print(f"FINAL VERDICT")
    print(f"{'='*60}")
    
    if after_second.count == after_first.count:
        print(f"✅ DUPLICATE FILTERING WORKS!")
        print(f"   No new products added on second parse")
        print(f"   All {len(products2)} products were recognized as duplicates")
    else:
        print(f"❌ DUPLICATE FILTERING FAILED!")
        print(f"   Added {after_second.count - after_first.count} duplicate products")
        print(f"   Expected: 0 new products")
        print(f"   Got: {after_second.count - after_first.count} new products")
    
    print(f"{'='*60}\n")

if __name__ == "__main__":
    asyncio.run(test_duplicate_filtering())
