"""
Workflow 4: Supabase Product Sync
Syncs products to Supabase with upsert pattern (INSERT new, UPDATE existing).
"""

import os
from typing import List, Dict
from datetime import datetime
from prefect import flow, task
from prefect.logging import get_run_logger
from supabase import create_client, Client


@task(name="init-db-client")
def init_db_client():
    """
    Initialize PostgreSQL client.
    
    Returns:
        psycopg2 connection
    """
    logger = get_run_logger()
    
    import psycopg2
    
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "5432")
    dbname = os.getenv("DB_NAME", "christmas_scraper")
    user = os.getenv("DB_USER", "test")
    password = os.getenv("DB_PASSWORD", "test")
    
    if not all([host, dbname, user, password]):
        logger.error("Database credentials missing!")
        raise ValueError("Missing database credentials")
    
    conn = psycopg2.connect(
        host=host,
        port=port,
        dbname=dbname,
        user=user,
        password=password
    )
    logger.info("PostgreSQL client initialized")
    return conn


@task(name="check-existing-products")
def check_existing_products(client: Client, asins: List[str]) -> Dict[str, Dict]:
    """
    Check which products already exist in database.
    
    Args:
        client: Supabase client
        asins: List of ASINs to check
    
    Returns:
        Dict mapping ASIN to existing product data
    """
    logger = get_run_logger()
    
    try:
        # Query in batches of 100 (Supabase limit)
        existing = {}
        for i in range(0, len(asins), 100):
            batch = asins[i:i+100]
            response = client.table("amazon_products").select("*").in_("asin", batch).execute()
            
            for product in response.data:
                existing[product["asin"]] = product
        
        logger.info(f"Found {len(existing)} existing products out of {len(asins)} ASINs")
        return existing
        
    except Exception as e:
        logger.error(f"Failed to check existing products: {e}")
        return {}


@task(name="prepare-inserts")
def prepare_inserts(products: List[Dict], existing: Dict[str, Dict]) -> List[Dict]:
    """
    Prepare INSERT data for new products.
    
    Args:
        products: List of product dicts
        existing: Dict of existing products
    
    Returns:
        List of products to insert
    """
    logger = get_run_logger()
    
    inserts = []
    for product in products:
        asin = product.get("asin")
        if asin and asin not in existing:
            # New product - prepare for INSERT
            insert_data = {
                "asin": asin,
                "title": product.get("title", ""),
                "price": product.get("price"),
                "currency": product.get("currency", "USD"),
                "rating": product.get("rating"),
                "review_count": product.get("review_count"),
                "bsr_overall": product.get("bsr_overall"),
                "bsr_category": product.get("bsr_category"),
                "bsr_rank": product.get("bsr_rank"),
                "image_url": product.get("image_url"),
                "product_url": product.get("product_url"),
                "keywords": [product.get("keyword")] if product.get("keyword") else [],
                "first_seen_at": datetime.now().isoformat(),
                "last_updated_at": datetime.now().isoformat(),
                "price_history": [{"date": datetime.now().date().isoformat(), "price": product.get("price")}] if product.get("price") else [],
                "bsr_history": [{"date": datetime.now().date().isoformat(), "bsr": product.get("bsr_overall")}] if product.get("bsr_overall") else []
            }
            inserts.append(insert_data)
    
    logger.info(f"Prepared {len(inserts)} products for INSERT")
    return inserts


@task(name="prepare-updates")
def prepare_updates(products: List[Dict], existing: Dict[str, Dict]) -> List[Dict]:
    """
    Prepare UPDATE data for existing products.
    
    Args:
        products: List of product dicts
        existing: Dict of existing products
    
    Returns:
        List of products to update
    """
    logger = get_run_logger()
    
    updates = []
    for product in products:
        asin = product.get("asin")
        if asin and asin in existing:
            # Existing product - prepare for UPDATE
            old_product = existing[asin]
            
            # Append to history arrays
            price_history = old_product.get("price_history", [])
            if product.get("price"):
                price_history.append({
                    "date": datetime.now().date().isoformat(),
                    "price": product.get("price")
                })
            
            bsr_history = old_product.get("bsr_history", [])
            if product.get("bsr_overall"):
                bsr_history.append({
                    "date": datetime.now().date().isoformat(),
                    "bsr": product.get("bsr_overall")
                })
            
            # Merge keywords
            old_keywords = old_product.get("keywords", [])
            new_keyword = product.get("keyword")
            if new_keyword and new_keyword not in old_keywords:
                old_keywords.append(new_keyword)
            
            update_data = {
                "asin": asin,
                "title": product.get("title") or old_product.get("title"),
                "price": product.get("price") or old_product.get("price"),
                "rating": product.get("rating") or old_product.get("rating"),
                "review_count": product.get("review_count") or old_product.get("review_count"),
                "bsr_overall": product.get("bsr_overall") or old_product.get("bsr_overall"),
                "bsr_category": product.get("bsr_category") or old_product.get("bsr_category"),
                "bsr_rank": product.get("bsr_rank") or old_product.get("bsr_rank"),
                "image_url": product.get("image_url") or old_product.get("image_url"),
                "keywords": old_keywords,
                "last_updated_at": datetime.now().isoformat(),
                "price_history": price_history,
                "bsr_history": bsr_history
            }
            updates.append(update_data)
    
    logger.info(f"Prepared {len(updates)} products for UPDATE")
    return updates


@task(name="batch-upsert")
def batch_upsert(client: Client, inserts: List[Dict], updates: List[Dict]) -> Dict:
    """
    Execute batch INSERT and UPDATE operations.
    
    Args:
        client: Supabase client
        inserts: List of products to insert
        updates: List of products to update
    
    Returns:
        Stats dict with counts
    """
    logger = get_run_logger()
    
    inserted_count = 0
    updated_count = 0
    errors = []
    
    # INSERT new products
    if inserts:
        try:
            # Batch inserts (100 at a time)
            for i in range(0, len(inserts), 100):
                batch = inserts[i:i+100]
                response = client.table("amazon_products").insert(batch).execute()
                inserted_count += len(batch)
                logger.info(f"Inserted batch {i//100 + 1}: {len(batch)} products")
        except Exception as e:
            logger.error(f"INSERT failed: {e}")
            errors.append(str(e))
    
    # UPDATE existing products
    if updates:
        try:
            # Update one by one (Supabase doesn't support bulk update)
            for update_data in updates:
                asin = update_data.pop("asin")
                response = client.table("amazon_products").update(update_data).eq("asin", asin).execute()
                updated_count += 1
                
                # Progress update every 50
                if updated_count % 50 == 0:
                    logger.info(f"Updated {updated_count}/{len(updates)} products")
        except Exception as e:
            logger.error(f"UPDATE failed: {e}")
            errors.append(str(e))
    
    stats = {
        "inserted": inserted_count,
        "updated": updated_count,
        "errors": len(errors),
        "error_messages": errors[:10]  # First 10 errors
    }
    
    logger.info(f"Upsert complete: {inserted_count} inserted, {updated_count} updated, {len(errors)} errors")
    return stats


@flow(name="supabase-product-sync", log_prints=True)
def supabase_product_sync(products: List[Dict]) -> Dict:
    """
    Sync products to Supabase database.
    
    Args:
        products: List of product dicts
    
    Returns:
        Stats dict with insert/update counts
    """
    print("=" * 80)
    print("💾 SUPABASE PRODUCT SYNC")
    print("=" * 80)
    
    if not products:
        print("⚠️  No products to sync!")
        return {"inserted": 0, "updated": 0, "errors": 0}
    
    # Step 1: Initialize Supabase
    print(f"\n🔌 Connecting to Supabase...")
    client = init_supabase_client()
    print(f"✅ Connected")
    
    # Step 2: Check existing products
    print(f"\n🔍 Checking for existing products...")
    asins = [p.get("asin") for p in products if p.get("asin")]
    existing = check_existing_products(client, asins)
    print(f"✅ Found {len(existing)} existing products")
    
    # Step 3: Prepare INSERTs
    print(f"\n📝 Preparing INSERT data...")
    inserts = prepare_inserts(products, existing)
    print(f"✅ Prepared {len(inserts)} new products for INSERT")
    
    # Step 4: Prepare UPDATEs
    print(f"\n📝 Preparing UPDATE data...")
    updates = prepare_updates(products, existing)
    print(f"✅ Prepared {len(updates)} existing products for UPDATE")
    
    # Step 5: Execute upsert
    print(f"\n💾 Executing database operations...")
    stats = batch_upsert(client, inserts, updates)
    
    # Summary
    print(f"\n" + "=" * 80)
    print(f"🎉 SYNC COMPLETE!")
    print(f"   Inserted: {stats['inserted']} new products")
    print(f"   Updated: {stats['updated']} existing products")
    print(f"   Errors: {stats['errors']}")
    if stats['error_messages']:
        print(f"\n⚠️  First errors:")
        for i, err in enumerate(stats['error_messages'][:3], 1):
            print(f"   {i}. {err}")
    print("=" * 80)
    
    return stats


if __name__ == "__main__":
    # Test with sample product
    test_products = [
        {
            "asin": "B0TEST123",
            "title": "Test Christmas T-Shirt",
            "price": 19.99,
            "currency": "USD",
            "rating": 4.5,
            "review_count": 100,
            "bsr_overall": 12345,
            "keyword": "christmas t-shirt"
        }
    ]
    result = supabase_product_sync(test_products)
    print(f"\n✅ SUCCESS: {result['inserted']} inserted, {result['updated']} updated")
