"""
Workflow 2: Amazon Search & Collect ASINs
Searches Amazon for each keyword and collects 15 ASINs per keyword (750 total per batch).
"""

import os
import time
from typing import List, Dict, Optional
from datetime import timedelta
from prefect import flow, task
from prefect.tasks import task_input_hash
from prefect.logging import get_run_logger
from apify_client import ApifyClient


@task(
    name="search-amazon-keyword",
    retries=5,
    retry_delay_seconds=[3, 9, 27, 81, 243],
    cache_key_fn=task_input_hash,
    cache_expiration=timedelta(hours=3)
)
def search_amazon_keyword(keyword: str, max_results: int = 15) -> List[Dict]:
    """
    Search Amazon for a keyword and return product ASINs.
    
    Args:
        keyword: Search query
        max_results: Number of products to return (default 15)
    
    Returns:
        List of product dicts with ASIN, title, price, etc.
    """
    logger = get_run_logger()
    
    try:
        apify_token = os.getenv("APIFY_TOKEN")
        if not apify_token:
            logger.error("APIFY_TOKEN not set!")
            return []
        
        client = ApifyClient(apify_token)
        
        logger.info(f"Searching Amazon for: '{keyword}'")
        
        run = client.actor("axesso_data/amazon-search-scraper").call(
            run_input={
                "keyword": keyword,
                "domainCode": "com",
                "sortBy": "relevant",
                "maxPages": 1  # First page only (15 products)
            }
        )
        
        dataset = client.dataset(run["defaultDatasetId"])
        items = list(dataset.iterate_items())
        
        products = []
        for item in items[:max_results]:
            if isinstance(item, dict):
                asin = item.get("asin") or item.get("ASIN")
                if asin:
                    products.append({
                        "asin": asin,
                        "title": item.get("title", ""),
                        "price": item.get("price"),
                        "rating": item.get("rating"),
                        "url": item.get("url") or f"https://www.amazon.com/dp/{asin}",
                        "keyword": keyword
                    })
        
        logger.info(f"Found {len(products)} products for '{keyword}'")
        return products
        
    except Exception as e:
        logger.error(f"Failed to search '{keyword}': {e}")
        return []


@task(name="extract-asins")
def extract_asins(products: List[Dict]) -> List[str]:
    """
    Extract unique ASINs from product list.
    
    Args:
        products: List of product dicts
    
    Returns:
        List of unique ASINs
    """
    logger = get_run_logger()
    
    asins = []
    seen = set()
    
    for product in products:
        asin = product.get("asin")
        if asin and asin not in seen:
            asins.append(asin)
            seen.add(asin)
    
    logger.info(f"Extracted {len(asins)} unique ASINs from {len(products)} products")
    return asins


@task(name="load-asin-cache")
def load_asin_cache(cache_file: str = "/tmp/christmas_asins_cache.txt") -> set:
    """
    Load previously scraped ASINs from cache.
    
    Args:
        cache_file: Path to cache file
    
    Returns:
        Set of cached ASINs
    """
    logger = get_run_logger()
    
    try:
        if os.path.exists(cache_file):
            with open(cache_file, 'r') as f:
                cached = set(line.strip() for line in f if line.strip())
            logger.info(f"Loaded {len(cached)} ASINs from cache")
            return cached
        else:
            logger.info("No cache file found, starting fresh")
            return set()
    except Exception as e:
        logger.error(f"Failed to load cache: {e}")
        return set()


@task(name="filter-new-asins")
def filter_new_asins(asins: List[str], cached: set) -> List[str]:
    """
    Filter to only new ASINs not in cache.
    
    Args:
        asins: List of ASINs
        cached: Set of cached ASINs
    
    Returns:
        List of new ASINs only
    """
    logger = get_run_logger()
    
    new_asins = [asin for asin in asins if asin not in cached]
    
    logger.info(f"Filtered: {len(asins)} total → {len(new_asins)} new ASINs")
    return new_asins


@task(name="save-asin-cache")
def save_asin_cache(asins: List[str], cache_file: str = "/tmp/christmas_asins_cache.txt") -> None:
    """
    Append new ASINs to cache file.
    
    Args:
        asins: List of ASINs to cache
        cache_file: Path to cache file
    """
    logger = get_run_logger()
    
    try:
        with open(cache_file, 'a') as f:
            f.write('\n'.join(asins) + '\n')
        logger.info(f"Appended {len(asins)} ASINs to cache")
    except Exception as e:
        logger.error(f"Failed to save cache: {e}")


@flow(name="amazon-search-collect-asins", log_prints=True)
def amazon_search_collect_asins(keywords: List[str], max_products_per_keyword: int = 15) -> List[str]:
    """
    Search Amazon for all keywords and collect ASINs.
    
    Args:
        keywords: List of search keywords
        max_products_per_keyword: Max products per keyword (default 15)
    
    Returns:
        List of unique ASINs
    """
    print("=" * 80)
    print("🔍 AMAZON SEARCH & COLLECT ASINs")
    print("=" * 80)
    
    # Step 1: Load cache
    print(f"\n💾 Loading ASIN cache...")
    cached_asins = load_asin_cache()
    print(f"✅ Loaded {len(cached_asins)} cached ASINs")
    
    # Step 2: Search Amazon for each keyword
    print(f"\n🔍 Searching Amazon for {len(keywords)} keywords...")
    print(f"⏱️  Estimated time: {len(keywords) * 2 / 60:.1f} minutes (with 2s rate limiting)")
    
    all_products = []
    for i, keyword in enumerate(keywords):
        products = search_amazon_keyword(keyword, max_products_per_keyword)
        all_products.extend(products)
        
        # Rate limiting (except last call)
        if i < len(keywords) - 1:
            time.sleep(2)
        
        # Progress update every 10 keywords
        if (i + 1) % 10 == 0:
            print(f"  Progress: {i+1}/{len(keywords)} keywords searched ({len(all_products)} products found)")
    
    print(f"✅ Search complete: {len(all_products)} total products from {len(keywords)} keywords")
    
    # Step 3: Extract ASINs
    print(f"\n📦 Extracting unique ASINs...")
    all_asins = extract_asins(all_products)
    print(f"✅ Extracted {len(all_asins)} unique ASINs")
    
    # Step 4: Filter to new ASINs only
    print(f"\n🧹 Filtering to new ASINs...")
    new_asins = filter_new_asins(all_asins, cached_asins)
    print(f"✅ Result: {len(new_asins)} new ASINs (skipped {len(all_asins) - len(new_asins)} cached)")
    
    # Step 5: Save to cache
    if new_asins:
        print(f"\n💾 Saving new ASINs to cache...")
        save_asin_cache(new_asins)
    
    # Step 6: Show sample
    print(f"\n📊 Sample ASINs (first 20):")
    for i, asin in enumerate(all_asins[:20], 1):
        print(f"  {i:2d}. {asin}")
    
    print(f"\n" + "=" * 80)
    print(f"🎉 ASIN COLLECTION COMPLETE: {len(all_asins)} ASINs collected!")
    print("=" * 80)
    
    return all_asins


if __name__ == "__main__":
    # Test with sample keywords
    test_keywords = ["christmas t-shirt", "santa tee", "holiday tshirt"]
    result = amazon_search_collect_asins(test_keywords, max_products_per_keyword=5)
    print(f"\n✅ SUCCESS: {len(result)} ASINs collected")
