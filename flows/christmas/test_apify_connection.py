#!/usr/bin/env python3
"""
Quick test of Apify API connectivity and BSR extraction.
Tests all 3 Apify actors used in workflows.
"""

import os
from apify_client import ApifyClient

APIFY_TOKEN = "YOUR_APIFY_TOKEN"

def test_autocomplete():
    """Test Amazon Search Autocomplete Scraper."""
    print("\n" + "=" * 80)
    print("TEST 1: Amazon Search Autocomplete Scraper")
    print("=" * 80)
    
    try:
        client = ApifyClient(APIFY_TOKEN)
        
        run = client.actor("pintostudio/amazon-search-autocomplete-scraper").call(
            run_input={
                "query": "christmas t-shirt",
                "countryIso": "us"
            }
        )
        
        dataset = client.dataset(run["defaultDatasetId"])
        items = list(dataset.iterate_items())
        
        print(f"✅ SUCCESS: Got {len(items)} suggestions")
        if items:
            print(f"Sample suggestions:")
            for item in items[:5]:
                if isinstance(item, dict):
                    print(f"  - {item.get('suggestion', item)}")
                else:
                    print(f"  - {item}")
        
        return True
        
    except Exception as e:
        print(f"❌ FAILED: {e}")
        return False


def test_search():
    """Test Amazon Search Scraper."""
    print("\n" + "=" * 80)
    print("TEST 2: Amazon Search Scraper")
    print("=" * 80)
    
    try:
        client = ApifyClient(APIFY_TOKEN)
        
        run = client.actor("axesso_data/amazon-search-scraper").call(
            run_input=[{
                "keyword": "christmas t-shirt mens",
                "domainCode": "com",
                "sortBy": "relevant",
                "maxPages": 1,
                "category": "aps"
            }]
        )
        
        dataset = client.dataset(run["defaultDatasetId"])
        items = list(dataset.iterate_items())
        
        asins = []
        for item in items[:5]:
            if isinstance(item, dict):
                asin = item.get("asin") or item.get("ASIN")
                if asin:
                    asins.append(asin)
        
        print(f"✅ SUCCESS: Got {len(items)} search results")
        if asins:
            print(f"Sample ASINs:")
            for asin in asins:
                print(f"  - {asin}")
        
        return True
        
    except Exception as e:
        print(f"❌ FAILED: {e}")
        return False


def test_product_details():
    """Test Amazon Products & Bestsellers Scraper (BSR!)."""
    print("\n" + "=" * 80)
    print("TEST 3: Amazon Products & Bestsellers Scraper (curious_coder)")
    print("=" * 80)
    
    try:
        client = ApifyClient(APIFY_TOKEN)
        
        # Test ASIN (known to have BSR)
        test_asin = "B0BDXYHL9P"  # Peanuts Snoopy Christmas t-shirt
        
        run = client.actor("curious_coder/amazon-scraper").call(
            run_input={
                "urls": [{"url": f"https://www.amazon.com/dp/{test_asin}", "method": "GET"}],
                "count": 1,
                "deepScrape": True,
                "proxy": {
                    "useApifyProxy": False
                }
            }
        )
        
        dataset = client.dataset(run["defaultDatasetId"])
        items = list(dataset.iterate_items())
        
        if items:
            product = items[0]
            
            asin = product.get("asin") or product.get("ASIN")
            title = product.get("title", "")
            
            # Extract BSR
            bsr_overall = None
            bsr_category = None
            best_sellers_rank = product.get("bestSellersRank", [])
            
            if best_sellers_rank and isinstance(best_sellers_rank, list):
                first_bsr = best_sellers_rank[0]
                if isinstance(first_bsr, dict):
                    rank_str = first_bsr.get("rank", "")
                    if rank_str:
                        bsr_overall = int(''.join(c for c in str(rank_str) if c.isdigit()))
                        bsr_category = first_bsr.get("categoryName", "")
            
            print(f"✅ SUCCESS: Got product details")
            print(f"ASIN: {asin}")
            print(f"Title: {title[:80]}...")
            print(f"BSR Overall: {bsr_overall}")
            print(f"BSR Category: {bsr_category}")
            print(f"Price: ${product.get('priceAmount', 'N/A')}")
            print(f"Rating: {product.get('stars', 'N/A')}")
            
            if bsr_overall:
                print(f"\n✅ BSR EXTRACTION WORKING! BSR = {bsr_overall}")
                return True
            else:
                print(f"\n⚠️  WARNING: No BSR found for this product")
                return False
        else:
            print(f"❌ FAILED: No product data returned")
            return False
        
    except Exception as e:
        print(f"❌ FAILED: {e}")
        return False


def main():
    print("\n" + "=" * 80)
    print("🧪 APIFY API CONNECTION TESTS")
    print("=" * 80)
    print(f"Token: {APIFY_TOKEN[:20]}...")
    
    results = []
    
    # Test 1: Autocomplete
    results.append(("Autocomplete", test_autocomplete()))
    
    # Test 2: Search
    results.append(("Search", test_search()))
    
    # Test 3: Product Details (BSR!)
    results.append(("Product Details (BSR)", test_product_details()))
    
    # Summary
    print("\n" + "=" * 80)
    print("📊 TEST SUMMARY")
    print("=" * 80)
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status} - {name}")
    
    print(f"\nResult: {passed}/{total} tests passed")
    
    if passed == total:
        print("\n🎉 ALL TESTS PASSED! Ready to run workflows.")
    else:
        print("\n⚠️  SOME TESTS FAILED! Check API credentials.")
    
    print("=" * 80)


if __name__ == "__main__":
    main()
