"""
Workflow 3: Amazon Product Details Scraper
Fetches complete product details (BSR, price, rating, images) for each ASIN.
"""

import os
import time
from typing import List, Dict, Optional
from datetime import timedelta, datetime
from prefect import flow, task
from prefect.tasks import task_input_hash
from prefect.logging import get_run_logger
from apify_client import ApifyClient


@task(
    name="scrape-product-batch",
    retries=5,
    retry_delay_seconds=[3, 9, 27, 81, 243],
    cache_key_fn=task_input_hash,
    cache_expiration=timedelta(hours=1)
)
def scrape_product_batch(asins: List[str]) -> List[Dict]:
    """
    Scrape product details for a batch of ASINs.
    
    Args:
        asins: List of ASINs (max 50)
    
    Returns:
        List of product detail dicts
    """
    logger = get_run_logger()
    
    try:
        apify_token = os.getenv("APIFY_TOKEN")
        if not apify_token:
            logger.error("APIFY_TOKEN not set!")
            return []
        
        client = ApifyClient(apify_token)
        
        # Convert ASINs to URLs
        urls = [{"url": f"https://www.amazon.com/dp/{asin}", "method": "GET"} for asin in asins]
        
        logger.info(f"Scraping {len(asins)} products...")
        
        run = client.actor("curious_coder/amazon-scraper").call(
            run_input={
                "urls": urls,
                "count": len(asins),
                "deepScrape": True
            }
        )
        
        dataset = client.dataset(run["defaultDatasetId"])
        items = list(dataset.iterate_items())
        
        products = []
        for item in items:
            if isinstance(item, dict):
                products.append(item)
        
        logger.info(f"Scraped {len(products)} products successfully")
        return products
        
    except Exception as e:
        logger.error(f"Failed to scrape batch: {e}")
        return []


@task(name="batch-asins")
def batch_asins(asins: List[str], batch_size: int = 50) -> List[List[str]]:
    """
    Split ASINs into batches.
    
    Args:
        asins: List of ASINs
        batch_size: Size of each batch (default 50)
    
    Returns:
        List of ASIN batches
    """
    logger = get_run_logger()
    
    batches = []
    for i in range(0, len(asins), batch_size):
        batch = asins[i:i+batch_size]
        batches.append(batch)
    
    logger.info(f"Split {len(asins)} ASINs into {len(batches)} batches of {batch_size}")
    return batches


@task(name="parse-product-details")
def parse_product_details(raw_product: Dict) -> Optional[Dict]:
    """
    Parse raw product data into standardized format.
    
    Args:
        raw_product: Raw product data from Apify
    
    Returns:
        Parsed product dict or None if invalid
    """
    logger = get_run_logger()
    
    try:
        asin = raw_product.get("asin") or raw_product.get("ASIN")
        if not asin:
            logger.warning("Product missing ASIN, skipping")
            return None
        
        # Extract price
        price_str = raw_product.get("price", "")
        price = None
        if price_str:
            try:
                # Remove currency symbols and parse
                price_clean = ''.join(c for c in str(price_str) if c.isdigit() or c == '.')
                if price_clean:
                    price = float(price_clean)
            except:
                pass
        
        # Extract rating
        rating_str = raw_product.get("rating") or raw_product.get("stars")
        rating = None
        if rating_str:
            try:
                rating = float(rating_str)
            except:
                pass
        
        # Extract BSR
        bsr_overall = raw_product.get("bestseller_rank") or raw_product.get("bsr")
        if bsr_overall and isinstance(bsr_overall, str):
            try:
                bsr_overall = int(''.join(c for c in bsr_overall if c.isdigit()))
            except:
                bsr_overall = None
        
        product = {
            "asin": asin,
            "title": raw_product.get("title", "")[:500],  # Truncate long titles
            "price": price,
            "currency": "USD",
            "rating": rating,
            "review_count": raw_product.get("reviews_count") or raw_product.get("review_count"),
            "bsr_overall": bsr_overall,
            "bsr_category": raw_product.get("bsr_category"),
            "bsr_rank": raw_product.get("bsr_rank"),
            "image_url": raw_product.get("image") or raw_product.get("main_image"),
            "product_url": raw_product.get("url") or f"https://www.amazon.com/dp/{asin}",
            "scraped_at": datetime.now().isoformat()
        }
        
        return product
        
    except Exception as e:
        logger.error(f"Failed to parse product: {e}")
        return None


@task(name="validate-product-data")
def validate_product_data(products: List[Dict]) -> List[Dict]:
    """
    Validate and clean product data.
    
    Args:
        products: List of product dicts
    
    Returns:
        List of valid products
    """
    logger = get_run_logger()
    
    valid_products = []
    
    for product in products:
        # Required fields
        if not product.get("asin"):
            continue
        if not product.get("title"):
            continue
        
        # Default values for missing fields
        if product.get("price") is None:
            product["price"] = 0.0
        if product.get("rating") is None:
            product["rating"] = 0.0
        if product.get("review_count") is None:
            product["review_count"] = 0
        if product.get("bsr_overall") is None:
            product["bsr_overall"] = 999999
        
        valid_products.append(product)
    
    logger.info(f"Validated: {len(products)} → {len(valid_products)} valid products")
    return valid_products


@flow(name="amazon-product-details-scraper", log_prints=True)
def amazon_product_details_scraper(asins: List[str], batch_size: int = 50) -> List[Dict]:
    """
    Scrape complete product details for all ASINs.
    
    Args:
        asins: List of ASINs to scrape
        batch_size: Batch size for API calls (default 50)
    
    Returns:
        List of product detail dicts
    """
    print("=" * 80)
    print("📦 AMAZON PRODUCT DETAILS SCRAPER")
    print("=" * 80)
    
    # Step 1: Batch ASINs
    print(f"\n📋 Batching {len(asins)} ASINs into groups of {batch_size}...")
    asin_batches = batch_asins(asins, batch_size)
    print(f"✅ Created {len(asin_batches)} batches")
    
    # Step 2: Scrape each batch
    print(f"\n📦 Scraping product details...")
    print(f"⏱️  Estimated time: {len(asin_batches) * 3 / 60:.1f} minutes (with 3s rate limiting)")
    
    all_raw_products = []
    for i, batch in enumerate(asin_batches):
        print(f"  Batch {i+1}/{len(asin_batches)}: Scraping {len(batch)} ASINs...")
        raw_products = scrape_product_batch(batch)
        all_raw_products.extend(raw_products)
        
        # Rate limiting (except last batch)
        if i < len(asin_batches) - 1:
            time.sleep(3)
    
    print(f"✅ Scraped {len(all_raw_products)} products")
    
    # Step 3: Parse product details
    print(f"\n🔍 Parsing product details...")
    parsed_products = []
    for raw in all_raw_products:
        parsed = parse_product_details(raw)
        if parsed:
            parsed_products.append(parsed)
    print(f"✅ Parsed {len(parsed_products)} products")
    
    # Step 4: Validate data
    print(f"\n✅ Validating product data...")
    valid_products = validate_product_data(parsed_products)
    print(f"✅ Validated {len(valid_products)} products")
    
    # Step 5: Show sample
    print(f"\n📊 Sample products (first 5):")
    for i, product in enumerate(valid_products[:5], 1):
        print(f"  {i}. {product['asin']}: {product['title'][:60]}...")
        print(f"     Price: ${product.get('price', 0):.2f}, Rating: {product.get('rating', 0):.1f}, BSR: {product.get('bsr_overall', 'N/A')}")
    
    print(f"\n" + "=" * 80)
    print(f"🎉 PRODUCT SCRAPING COMPLETE: {len(valid_products)} products!")
    print("=" * 80)
    
    return valid_products


if __name__ == "__main__":
    # Test with sample ASINs
    test_asins = ["B0DGM1P87W", "B0C123XYZ", "B0ABC456"]  # Example ASINs
    result = amazon_product_details_scraper(test_asins[:2])  # Test with 2 ASINs
    print(f"\n✅ SUCCESS: {len(result)} products scraped")
