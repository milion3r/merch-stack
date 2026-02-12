"""
Complete Workflow Variant 01: Mens Christmas T-Shirt Scraper
Focus: Men's Christmas t-shirts

Continuous 24/7 scraping with all 4 steps:
1. Keyword Discovery (Amazon Autocomplete)
2. Search & Collect ASINs (Amazon Search)
3. Product Details Scraper (curious_coder - BSR!)
4. Supabase Sync (Upsert)
"""

import os
import time
import psycopg2
import psycopg2.extras
from typing import List, Dict, Optional, Set
from datetime import timedelta, datetime
from prefect import flow, task
from prefect.tasks import task_input_hash
from prefect.logging import get_run_logger
from apify_client import ApifyClient

# ============================================================================
# CONFIGURATION
# ============================================================================

# 50 Christmas seed terms (max 2-word combinations)
CHRISTMAS_TERMS = [
    "men",     "t-shirt",     "holiday",     "festive",
    "santa",     "elf",     "reindeer",     "snowman",
    "grinch",     "noel",     "jolly",     "merry",
    "winter",     "sleigh",     "christmas tree",     "santa claus",
    "jingle bells",     "candy cane",     "ugly sweater",     "secret santa",
    "christmas eve",     "christmas day",     "christmas party",     "christmas gift",
    "christmas lights",     "christmas carol",     "santa hat",     "elf costume",
    "reindeer antlers",     "snowman nose",     "christmas stocking",     "christmas wreath",
    "christmas ornament",     "gingerbread man",     "christmas miracle",     "christmas spirit",
    "christmas cheer",     "christmas magic",     "christmas cookie",     "christmas tradition",
    "christmas family",     "christmas joy",     "christmas wishes",     "christmas blessing",
    "christmas season",     "christmas time",     "christmas love",     "christmas peace",
    "christmas hope",     "christmas faith",     "christmas star",     "christmas angel",
    "christmas bell",     "christmas bow" 
]

PRODUCT_TYPES = ["t-shirt", "tee", "tshirt"]
WORKFLOW_NAME = "mens_christmas"
BATCH_SIZE_KEYWORDS = 50  # Keywords per iteration
BATCH_SIZE_ASINS = 50      # ASINs per product details batch


# ============================================================================
# STEP 1: KEYWORD DISCOVERY (Autocomplete)
# ============================================================================

@task(name="generate-seed-queries")
def generate_seed_queries() -> List[str]:
    """Generate 150 seed queries (50 terms × 3 product types)."""
    logger = get_run_logger()
    seeds = []
    
    for term in CHRISTMAS_TERMS:
        for product_type in PRODUCT_TYPES:
            seeds.append(f"{term} {product_type}")
    
    logger.info(f"Generated {len(seeds)} seed queries")
    return seeds


@task(
    name="call-autocomplete-api",
    retries=5,
    retry_delay_seconds=[3, 9, 27, 81, 243],
    cache_key_fn=task_input_hash,
    cache_expiration=timedelta(hours=6)
)
def call_autocomplete_api(seed: str) -> List[str]:
    """Call Apify autocomplete API for a single seed keyword."""
    logger = get_run_logger()
    
    try:
        apify_token = os.getenv("APIFY_TOKEN")
        if not apify_token:
            logger.error("APIFY_TOKEN not set!")
            return []
        
        client = ApifyClient(apify_token)
        
        logger.info(f"Autocomplete: {seed}")
        
        run = client.actor("pintostudio/amazon-search-autocomplete-scraper").call(
            run_input={
                "query": seed,
                "countryIso": "us"
            }
        )
        
        dataset = client.dataset(run["defaultDatasetId"])
        items = list(dataset.iterate_items())
        
        suggestions = []
        for item in items:
            if isinstance(item, dict) and "suggestion" in item:
                suggestions.append(item["suggestion"])
            elif isinstance(item, str):
                suggestions.append(item)
        
        logger.info(f"Got {len(suggestions)} suggestions for '{seed}'")
        return suggestions
        
    except Exception as e:
        logger.error(f"Autocomplete failed for '{seed}': {e}")
        return []


@task(name="deduplicate-keywords")
def deduplicate_keywords(suggestions: List[str]) -> List[str]:
    """Remove duplicates and filter to t-shirt related keywords."""
    logger = get_run_logger()
    
    unique: Set[str] = set()
    for suggestion in suggestions:
        cleaned = suggestion.lower().strip()
        if any(ptype in cleaned for ptype in ["t-shirt", "tee", "tshirt", "shirt"]):
            unique.add(cleaned)
    
    result = sorted(list(unique))
    logger.info(f"Deduplicated: {len(suggestions)} → {len(result)} unique t-shirt keywords")
    return result


# ============================================================================
# STEP 2: SEARCH & COLLECT ASINs
# ============================================================================

@task(
    name="search-amazon-keyword",
    retries=5,
    retry_delay_seconds=[3, 9, 27, 81, 243],
    cache_key_fn=task_input_hash,
    cache_expiration=timedelta(hours=3)
)
def search_amazon_keyword(keyword: str, max_results: int = 15) -> List[str]:
    """Search Amazon for keyword and return ASINs."""
    logger = get_run_logger()
    
    try:
        apify_token = os.getenv("APIFY_TOKEN")
        if not apify_token:
            logger.error("APIFY_TOKEN not set!")
            return []
        
        client = ApifyClient(apify_token)
        
        logger.info(f"Searching Amazon: '{keyword}'")
        
        run = client.actor("axesso_data/amazon-search-scraper").call(
            run_input=[{
                "keyword": keyword,
                "domainCode": "com",
                "sortBy": "relevant",
                "maxPages": 1,
                "category": "aps"
            }]
        )
        
        dataset = client.dataset(run["defaultDatasetId"])
        items = list(dataset.iterate_items())
        
        asins = []
        for item in items[:max_results]:
            if isinstance(item, dict):
                asin = item.get("asin") or item.get("ASIN")
                if asin and asin not in asins:
                    asins.append(asin)
        
        logger.info(f"Found {len(asins)} ASINs for '{keyword}'")
        return asins
        
    except Exception as e:
        logger.error(f"Search failed for '{keyword}': {e}")
        return []


# ============================================================================
# STEP 3: PRODUCT DETAILS SCRAPER (BSR!)
# ============================================================================

@task(
    name="scrape-product-details",
    retries=5,
    retry_delay_seconds=[5, 15, 45, 135, 405],
    cache_key_fn=task_input_hash,
    cache_expiration=timedelta(hours=1)
)
def scrape_product_details(asins: List[str]) -> List[Dict]:
    """
    Scrape complete product details including BSR.
    Uses curious_coder/amazon-scraper which returns BSR in bestSellersRank array.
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
        
        logger.info(f"Scraping details for {len(asins)} ASINs...")
        
        run = client.actor("curious_coder/amazon-scraper").call(
            run_input={
                "urls": urls,
                "count": len(asins),
                "deepScrape": True,
                "proxy": {
                    "useApifyProxy": False
                }
            }
        )
        
        dataset = client.dataset(run["defaultDatasetId"])
        items = list(dataset.iterate_items())
        
        products = []
        for item in items:
            if not isinstance(item, dict):
                continue
            
            # Extract ASIN
            asin = item.get("asin") or item.get("ASIN")
            if not asin:
                continue
            
            # Extract title
            title = item.get("title", "")
            if not title:
                continue
            
            # Extract BSR from bestSellersRank array
            bsr_overall = None
            bsr_category = None
            bsr_rank = None
            
            best_sellers_rank = item.get("bestSellersRank", [])
            if best_sellers_rank and isinstance(best_sellers_rank, list):
                # First entry is usually overall BSR
                first_bsr = best_sellers_rank[0]
                if isinstance(first_bsr, dict):
                    rank_str = first_bsr.get("rank", "")
                    if rank_str:
                        try:
                            bsr_overall = int(''.join(c for c in str(rank_str) if c.isdigit()))
                            bsr_category = first_bsr.get("categoryName", "")
                        except:
                            pass
                
                # Additional category BSR
                if len(best_sellers_rank) > 1:
                    second_bsr = best_sellers_rank[1]
                    if isinstance(second_bsr, dict):
                        rank_str = second_bsr.get("rank", "")
                        if rank_str:
                            try:
                                bsr_rank = int(''.join(c for c in str(rank_str) if c.isdigit()))
                            except:
                                pass
            
            # SKIP products without BSR
            if not bsr_overall:
                logger.warning(f"Skipping {asin} - no BSR found")
                continue
            
            # Extract price
            price = None
            price_amount = item.get("priceAmount") or item.get("price")
            if price_amount:
                try:
                    if isinstance(price_amount, (int, float)):
                        price = float(price_amount)
                    else:
                        price_clean = ''.join(c for c in str(price_amount) if c.isdigit() or c == '.')
                        if price_clean:
                            price = float(price_clean)
                except:
                    pass
            
            # Extract rating
            rating = None
            stars = item.get("stars") or item.get("rating")
            if stars:
                try:
                    rating = float(stars)
                except:
                    pass
            
            # Extract review count
            review_count = None
            ratings_count = item.get("ratingsCount") or item.get("review_count")
            if ratings_count:
                try:
                    if isinstance(ratings_count, int):
                        review_count = ratings_count
                    else:
                        review_clean = ''.join(c for c in str(ratings_count) if c.isdigit())
                        if review_clean:
                            review_count = int(review_clean)
                except:
                    pass
            
            # Extract image
            image_url = item.get("image") or item.get("main_image")
            
            # Extract product URL
            product_url = item.get("link") or item.get("url") or f"https://www.amazon.com/dp/{asin}"
            
            product = {
                "asin": asin,
                "title": title[:500],  # Truncate long titles
                "price": price,
                "currency": "USD",
                "rating": rating,
                "review_count": review_count,
                "bsr_overall": bsr_overall,
                "bsr_category": bsr_category,
                "bsr_rank": bsr_rank,
                "image_url": image_url,
                "product_url": product_url,
                "scraped_at": datetime.now().isoformat()
            }
            
            products.append(product)
            logger.info(f"✅ {asin}: BSR={bsr_overall}, Price=${price}, Title={title[:50]}...")
        
        logger.info(f"Scraped {len(products)} products with BSR (from {len(asins)} ASINs)")
        return products
        
    except Exception as e:
        logger.error(f"Product scraping failed: {e}")
        return []


# ============================================================================
# STEP 4: SUPABASE SYNC (Upsert)
# ============================================================================

@task(name="init-db-client")
def init_db_client():
    """Initialize PostgreSQL client."""
    logger = get_run_logger()
    
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "5432")
    dbname = os.getenv("DB_NAME", "christmas_scraper")
    user = os.getenv("DB_USER", "test")
    password = os.getenv("DB_PASSWORD", "test")
    
    conn = psycopg2.connect(
        host=host,
        port=port,
        dbname=dbname,
        user=user,
        password=password
    )
    logger.info("PostgreSQL connected")
    return conn


@task(name="check-existing-products")
def check_existing_products(conn, asins: List[str]) -> Dict[str, Dict]:
    """Check which products already exist in database."""
    logger = get_run_logger()
    
    try:
        cursor = conn.cursor()
        
        # Query in batches of 100
        existing = {}
        for i in range(0, len(asins), 100):
            batch = asins[i:i+100]
            placeholders = ','.join(['%s'] * len(batch))
            
            query = f"""
                SELECT asin, title, price, bsr_overall, bsr_history, price_history, keywords
                FROM amazon_products 
                WHERE asin IN ({placeholders})
            """
            
            cursor.execute(query, batch)
            rows = cursor.fetchall()
            
            for row in rows:
                existing[row[0]] = {
                    "asin": row[0],
                    "title": row[1],
                    "price": row[2],
                    "bsr_overall": row[3],
                    "bsr_history": row[4] or [],
                    "price_history": row[5] or [],
                    "keywords": row[6] or []
                }
        
        cursor.close()
        logger.info(f"Found {len(existing)}/{len(asins)} existing products")
        return existing
        
    except Exception as e:
        logger.error(f"Check existing failed: {e}")
        return {}


@task(name="upsert-products")
def upsert_products(conn, products: List[Dict], existing: Dict[str, Dict]) -> Dict:
    """
    Upsert products to database.
    INSERT new products, UPDATE existing products (BSR + price history).
    """
    logger = get_run_logger()
    
    inserted = 0
    updated = 0
    errors = 0
    
    try:
        cursor = conn.cursor()
        
        for product in products:
            asin = product["asin"]
            
            try:
                if asin in existing:
                    # UPDATE existing product
                    old_product = existing[asin]
                    
                    # Append to BSR history
                    bsr_history = old_product.get("bsr_history", [])
                    bsr_history.append({
                        "date": datetime.now().date().isoformat(),
                        "bsr": product["bsr_overall"]
                    })
                    
                    # Append to price history
                    price_history = old_product.get("price_history", [])
                    if product.get("price"):
                        price_history.append({
                            "date": datetime.now().date().isoformat(),
                            "price": product["price"]
                        })
                    
                    update_query = """
                        UPDATE amazon_products 
                        SET 
                            title = %s,
                            price = %s,
                            rating = %s,
                            review_count = %s,
                            bsr_overall = %s,
                            bsr_category = %s,
                            bsr_rank = %s,
                            bsr_history = %s,
                            price_history = %s,
                            last_updated_at = %s
                        WHERE asin = %s
                    """
                    
                    cursor.execute(update_query, (
                        product["title"],
                        product.get("price"),
                        product.get("rating"),
                        product.get("review_count"),
                        product["bsr_overall"],
                        product.get("bsr_category"),
                        product.get("bsr_rank"),
                        psycopg2.extras.Json(bsr_history),
                        psycopg2.extras.Json(price_history),
                        datetime.now(),
                        asin
                    ))
                    
                    updated += 1
                    logger.debug(f"Updated {asin}")
                    
                else:
                    # INSERT new product
                    insert_query = """
                        INSERT INTO amazon_products (
                            asin, title, price, currency, rating, review_count,
                            bsr_overall, bsr_category, bsr_rank,
                            image_url, product_url,
                            bsr_history, price_history, keywords,
                            first_seen_at, last_updated_at
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s,
                            %s, %s, %s,
                            %s, %s,
                            %s, %s, %s,
                            %s, %s
                        )
                    """
                    
                    bsr_history = [{"date": datetime.now().date().isoformat(), "bsr": product["bsr_overall"]}]
                    price_history = [{"date": datetime.now().date().isoformat(), "price": product.get("price")}] if product.get("price") else []
                    
                    cursor.execute(insert_query, (
                        asin,
                        product["title"],
                        product.get("price"),
                        product.get("currency", "USD"),
                        product.get("rating"),
                        product.get("review_count"),
                        product["bsr_overall"],
                        product.get("bsr_category"),
                        product.get("bsr_rank"),
                        product.get("image_url"),
                        product.get("product_url"),
                        psycopg2.extras.Json(bsr_history),
                        psycopg2.extras.Json(price_history),
                        psycopg2.extras.Json([]),
                        datetime.now(),
                        datetime.now()
                    ))
                    
                    inserted += 1
                    logger.info(f"✅ Inserted {asin}: {product['title'][:60]}...")
                    
            except Exception as e:
                errors += 1
                logger.error(f"Upsert failed for {asin}: {e}")
        
        conn.commit()
        cursor.close()
        
        stats = {
            "inserted": inserted,
            "updated": updated,
            "errors": errors,
            "total": len(products)
        }
        
        logger.info(f"Upsert complete: {inserted} inserted, {updated} updated, {errors} errors")
        return stats
        
    except Exception as e:
        conn.rollback()
        logger.error(f"Upsert batch failed: {e}")
        return {"inserted": 0, "updated": 0, "errors": len(products), "total": len(products)}


# ============================================================================
# MAIN CONTINUOUS WORKFLOW
# ============================================================================

@flow(name=f"{WORKFLOW_NAME}-continuous", log_prints=True)
def mens_christmas_scraper_continuous(max_iterations: int = None):
    """
    Continuous 24/7 scraping workflow with all 4 steps.
    
    Args:
        max_iterations: Max iterations to run (None = infinite)
    """
    print("\n" + "=" * 80)
    print(f"🎄 {WORKFLOW_NAME.upper()} - CONTINUOUS MODE 🎁")
    print("=" * 80)
    print(f"Start: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Max Iterations: {max_iterations or 'INFINITE'}")
    print("=" * 80)
    
    iteration = 0
    all_keywords = []
    total_products = 0
    total_inserted = 0
    total_updated = 0
    
    # Initialize DB connection (reusable)
    db_conn = init_db_client()
    
    while True:
        try:
            iteration += 1
            iter_start = time.time()
            
            print(f"\n{'='*80}")
            print(f"🔄 ITERATION {iteration} - {datetime.now().strftime('%H:%M:%S')}")
            print(f"{'='*80}")
            
            # === PHASE 1: Keyword Discovery (every 10 iterations) ===
            if iteration % 10 == 1:
                print(f"\n🔍 PHASE 1: Keyword Discovery (Autocomplete)...")
                seeds = generate_seed_queries()
                print(f"  Generated {len(seeds)} seed queries")
                
                # Call autocomplete for all seeds (with rate limiting)
                all_suggestions = []
                for i, seed in enumerate(seeds):
                    suggestions = call_autocomplete_api(seed)
                    all_suggestions.extend(suggestions)
                    
                    if (i + 1) % 10 == 0:
                        print(f"  Progress: {i+1}/{len(seeds)} seeds ({len(all_suggestions)} suggestions so far)")
                    
                    # Rate limiting
                    if i < len(seeds) - 1:
                        time.sleep(2)
                
                # Deduplicate
                all_keywords = deduplicate_keywords(all_suggestions)
                print(f"✅ Keyword pool refreshed: {len(all_keywords)} unique keywords")
            
            # Select keyword batch for this iteration
            if not all_keywords:
                print("⚠️  No keywords available, running keyword discovery...")
                seeds = generate_seed_queries()
                all_suggestions = []
                for seed in seeds[:20]:  # Quick batch
                    suggestions = call_autocomplete_api(seed)
                    all_suggestions.extend(suggestions)
                    time.sleep(2)
                all_keywords = deduplicate_keywords(all_suggestions)
            
            start_idx = ((iteration - 1) * BATCH_SIZE_KEYWORDS) % len(all_keywords)
            end_idx = start_idx + BATCH_SIZE_KEYWORDS
            if end_idx <= len(all_keywords):
                keyword_batch = all_keywords[start_idx:end_idx]
            else:
                keyword_batch = all_keywords[start_idx:] + all_keywords[:end_idx - len(all_keywords)]
            
            print(f"\n📋 Processing keyword batch: {len(keyword_batch)} keywords")
            
            # === PHASE 2: Search & Collect ASINs ===
            print(f"\n🔎 PHASE 2: Search Amazon & Collect ASINs...")
            all_asins = []
            for i, keyword in enumerate(keyword_batch):
                asins = search_amazon_keyword(keyword, max_results=15)
                all_asins.extend(asins)
                
                if (i + 1) % 10 == 0:
                    print(f"  Progress: {i+1}/{len(keyword_batch)} keywords ({len(all_asins)} ASINs)")
                
                # Rate limiting
                if i < len(keyword_batch) - 1:
                    time.sleep(2)
            
            # Deduplicate ASINs
            unique_asins = list(set(all_asins))
            print(f"✅ Collected {len(unique_asins)} unique ASINs (from {len(all_asins)} total)")
            
            # === PHASE 3: Product Details Scraper (BSR!) ===
            print(f"\n📦 PHASE 3: Scrape Product Details (with BSR)...")
            
            # Batch ASINs
            asin_batches = []
            for i in range(0, len(unique_asins), BATCH_SIZE_ASINS):
                batch = unique_asins[i:i + BATCH_SIZE_ASINS]
                asin_batches.append(batch)
            
            print(f"  Split into {len(asin_batches)} batches of {BATCH_SIZE_ASINS}")
            
            all_products = []
            for i, asin_batch in enumerate(asin_batches):
                print(f"  Batch {i+1}/{len(asin_batches)}: Scraping {len(asin_batch)} ASINs...")
                products = scrape_product_details(asin_batch)
                all_products.extend(products)
                
                # Rate limiting between batches
                if i < len(asin_batches) - 1:
                    time.sleep(5)
            
            print(f"✅ Scraped {len(all_products)} products with BSR")
            
            # === PHASE 4: Supabase Sync (Upsert) ===
            if all_products:
                print(f"\n💾 PHASE 4: Sync to Supabase...")
                
                # Check existing
                product_asins = [p["asin"] for p in all_products]
                existing = check_existing_products(db_conn, product_asins)
                print(f"  Found {len(existing)} existing products")
                
                # Upsert
                stats = upsert_products(db_conn, all_products, existing)
                
                total_products += len(all_products)
                total_inserted += stats["inserted"]
                total_updated += stats["updated"]
                
                print(f"✅ Synced: {stats['inserted']} inserted, {stats['updated']} updated, {stats['errors']} errors")
            else:
                print("⚠️  No products to sync")
            
            # === Iteration Summary ===
            iter_duration = time.time() - iter_start
            print(f"\n{'='*80}")
            print(f"✅ ITERATION {iteration} COMPLETE")
            print(f"  Duration: {iter_duration:.1f}s")
            print(f"  Keywords: {len(keyword_batch)}")
            print(f"  ASINs: {len(unique_asins)}")
            print(f"  Products: {len(all_products)}")
            print(f"  TOTAL STATS:")
            print(f"    Products Scraped: {total_products}")
            print(f"    Inserted: {total_inserted}")
            print(f"    Updated: {total_updated}")
            print(f"{'='*80}\n")
            
            # Check max iterations
            if max_iterations and iteration >= max_iterations:
                print(f"🏁 Reached max iterations ({max_iterations}), stopping...")
                break
            
            # Adaptive delay (30-60s)
            if len(all_products) > 0:
                success_rate = 1.0 - (stats.get("errors", 0) / len(all_products))
                if success_rate > 0.95:
                    delay = 30
                elif success_rate > 0.80:
                    delay = 45
                else:
                    delay = 60
            else:
                delay = 30
            
            print(f"⏸️  Waiting {delay}s before next iteration...\n")
            time.sleep(delay)
            
        except KeyboardInterrupt:
            print("\n⚠️  Interrupted by user, stopping...")
            break
        except Exception as e:
            print(f"\n❌ ERROR in iteration {iteration}: {e}")
            print(f"  Waiting 60s before retry...")
            time.sleep(60)
    
    # Cleanup
    db_conn.close()
    
    print(f"\n{'='*80}")
    print(f"🏁 WORKFLOW STOPPED")
    print(f"  Total Iterations: {iteration}")
    print(f"  Total Products: {total_products}")
    print(f"  Inserted: {total_inserted}")
    print(f"  Updated: {total_updated}")
    print(f"{'='*80}\n")


if __name__ == "__main__":
    # Test with 2 iterations
    mens_christmas_scraper_continuous(max_iterations=2)
