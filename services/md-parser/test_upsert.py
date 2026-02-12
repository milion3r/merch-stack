#!/usr/bin/env python3
"""
Test UPSERT logic without rate limits.
"""
import asyncio
import os
from supabase_client import SupabaseClient

async def test_upsert():
    """Test smart UPSERT: INSERT new + UPDATE existing."""
    
    # Initialize client
    supabase_url = "https://mlqltnfqzjovjwpvjpbi.supabase.co"
    supabase_key = os.getenv("SUPABASE_ANON_KEY")
    
    if not supabase_key:
        print("❌ Set SUPABASE_ANON_KEY environment variable")
        return
    
    client = SupabaseClient(supabase_url, supabase_key)
    
    # Test data: 3 products (2 will be new, 1 will update)
    products = [
        {
            "asin": "TEST001",
            "title": "Test Product 1",
            "price": "$19.99",
            "bsr": "100",
            "image_url": "https://example.com/1.jpg",
            "source_url": "https://amazon.com/test1",
            "parser_version": "2.0.0"
        },
        {
            "asin": "TEST002",
            "title": "Test Product 2",
            "price": "$29.99",
            "bsr": "200",
            "image_url": "https://example.com/2.jpg",
            "source_url": "https://amazon.com/test2",
            "parser_version": "2.0.0"
        },
        {
            "asin": "TEST003",
            "title": "Test Product 3",
            "price": "$39.99",
            "bsr": "300",
            "image_url": "https://example.com/3.jpg",
            "source_url": "https://amazon.com/test3",
            "parser_version": "2.0.0"
        }
    ]
    
    print("\n" + "="*60)
    print("TEST 1: First insert (all new products)")
    print("="*60)
    
    result1 = await client.upsert_products(
        table_name="amazon_products",
        products=products,
        batch_size=100
    )
    
    print(f"✅ Result 1:")
    print(f"   Total:    {result1['total']}")
    print(f"   Inserted: {result1['inserted']}")
    print(f"   Updated:  {result1['updated']}")
    print(f"   Failed:   {result1['failed']}")
    
    # Verify in database
    test_products = client.query("amazon_products", filters={"asin": "TEST001"}, limit=1)
    if test_products:
        print(f"\n📊 TEST001 in DB: price={test_products[0]['price']}, bsr={test_products[0]['bsr']}")
    
    print("\n" + "="*60)
    print("TEST 2: Second insert (update price + bsr)")
    print("="*60)
    
    # Update products: change price and BSR
    products[0]["price"] = "$24.99"  # TEST001: $19.99 → $24.99
    products[0]["bsr"] = "50"        # TEST001: 100 → 50
    products[1]["price"] = "$34.99"  # TEST002: $29.99 → $34.99
    products[1]["bsr"] = "150"       # TEST002: 200 → 150
    
    result2 = await client.upsert_products(
        table_name="amazon_products",
        products=products,
        batch_size=100
    )
    
    print(f"✅ Result 2:")
    print(f"   Total:    {result2['total']}")
    print(f"   Inserted: {result2['inserted']}")
    print(f"   Updated:  {result2['updated']}")
    print(f"   Failed:   {result2['failed']}")
    
    # Verify updates
    test_products = client.query("amazon_products", filters={"asin": "TEST001"}, limit=1)
    if test_products:
        print(f"\n📊 TEST001 after update: price={test_products[0]['price']}, bsr={test_products[0]['bsr']}")
        print(f"   Expected: price=$24.99, bsr=50")
        
        if test_products[0]['price'] == "$24.99" and test_products[0]['bsr'] == "50":
            print("   ✅ UPDATE works correctly!")
        else:
            print("   ❌ UPDATE failed!")
    
    print("\n" + "="*60)
    print("TEST 3: Mixed insert (1 new + 2 updates)")
    print("="*60)
    
    # Add 1 new product + update 2 existing
    mixed_products = [
        {
            "asin": "TEST001",
            "title": "Test Product 1",
            "price": "$25.99",  # Update
            "bsr": "40",        # Update
            "image_url": "https://example.com/1.jpg",
            "source_url": "https://amazon.com/test1",
            "parser_version": "2.0.0"
        },
        {
            "asin": "TEST004",  # NEW
            "title": "Test Product 4",
            "price": "$49.99",
            "bsr": "400",
            "image_url": "https://example.com/4.jpg",
            "source_url": "https://amazon.com/test4",
            "parser_version": "2.0.0"
        }
    ]
    
    result3 = await client.upsert_products(
        table_name="amazon_products",
        products=mixed_products,
        batch_size=100
    )
    
    print(f"✅ Result 3:")
    print(f"   Total:    {result3['total']}")
    print(f"   Inserted: {result3['inserted']} (expected: 1)")
    print(f"   Updated:  {result3['updated']} (expected: 1)")
    print(f"   Failed:   {result3['failed']}")
    
    # Final verification
    test1 = client.query("amazon_products", filters={"asin": "TEST001"}, limit=1)
    test4 = client.query("amazon_products", filters={"asin": "TEST004"}, limit=1)
    
    if test1:
        print(f"\n📊 TEST001 final: price={test1[0]['price']}, bsr={test1[0]['bsr']}")
        print(f"   Expected: price=$25.99, bsr=40")
    
    if test4:
        print(f"📊 TEST004 (new): price={test4[0]['price']}, bsr={test4[0]['bsr']}")
        print(f"   Expected: price=$49.99, bsr=400")
    
    print("\n" + "="*60)
    print("CLEANUP: Deleting test products")
    print("="*60)
    
    # Cleanup
    try:
        for asin in ["TEST001", "TEST002", "TEST003", "TEST004"]:
            client.client.table("amazon_products").delete().eq("asin", asin).execute()
        print("✅ Test products deleted")
    except Exception as e:
        print(f"⚠️ Cleanup failed: {e}")
    
    print("="*60 + "\n")

if __name__ == "__main__":
    asyncio.run(test_upsert())
