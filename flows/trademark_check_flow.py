import os
import json
import asyncio
from datetime import datetime, timedelta
from prefect import flow, task, get_run_logger
from prefect.blocks.system import Secret
from supabase import create_client, Client
from apify_client import ApifyClient

# --- Configuration ---
SUPABASE_URL = "https://mlqltnfqzjovjwpvjpbi.supabase.co"
# TODO: Move to Prefect Secret in production
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im1scWx0bmZxempvdmp3cHZqcGJpIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc1NTMwOTc2MCwiZXhwIjoyMDcwODg1NzYwfQ.GXQSGsMQOGkyQGaRKri7iDBFvlr7VHu0NURftITIzY8"

# Apify Actor ID for Google Search
APIFY_GOOGLE_SEARCH_ACTOR = "apify/google-search-scraper"

@task
def get_supabase_client() -> Client:
    return create_client(SUPABASE_URL, SUPABASE_KEY)

@task
def get_apify_client() -> ApifyClient:
    # Try to get from Prefect Secret, fallback to env var or hardcoded (for dev)
    try:
        secret = Secret.load("apify-api-token")
        token = secret.get()
    except:
        # Fallback to the token we know (from mcp_config.json)
        token = "YOUR_APIFY_TOKEN"
    
    return ApifyClient(token)

@task
def fetch_pending_products(supabase: Client, limit: int = 5):
    """Fetch products that haven't been checked for trademarks recently."""
    logger = get_run_logger()
    
    # Logic: trademark_last_checked is NULL OR older than 30 days
    # Note: Supabase Python client query building can be tricky for OR conditions with dates.
    # For simplicity, we'll fetch NULLs first, then old dates if needed.
    
    # 1. Fetch NULLs
    response = supabase.table("products") \
        .select("*") \
        .is_("trademark_last_checked", "null") \
        .limit(limit) \
        .execute()
    
    products = response.data
    
    if len(products) < limit:
        # 2. Fetch older than 30 days
        cutoff = (datetime.now() - timedelta(days=30)).isoformat()
        remaining = limit - len(products)
        response_old = supabase.table("products") \
            .select("*") \
            .lt("trademark_last_checked", cutoff) \
            .limit(remaining) \
            .execute()
        products.extend(response_old.data)
        
    logger.info(f"Fetched {len(products)} products for trademark check.")
    return products

@task
def check_internal_blacklist(supabase: Client, products: list):
    """Check against excluded_brands table."""
    logger = get_run_logger()
    checked_products = []
    
    # Fetch all excluded brands (assuming list is small enough for memory)
    # In prod, query specifically for the brands in the batch
    ex_brands_resp = supabase.table("excluded_brands") \
        .select("brand_id, brands(name)") \
        .execute()
    
    # Create a set of normalized brand names
    excluded_names = set()
    for item in ex_brands_resp.data:
        if item.get('brands') and item['brands'].get('name'):
             excluded_names.add(item['brands']['name'].lower().strip())

    for p in products:
        brand = p.get('brand', '').lower().strip() if p.get('brand') else ''
        if brand and brand in excluded_names:
            p['trademark_risk_level'] = 'High'
            p['trademark_recommendation'] = 'Blocked by Internal Blacklist'
            p['trademark_details'] = {'source': 'internal_blacklist'}
            p['skip_external_check'] = True
        else:
            p['skip_external_check'] = False
        checked_products.append(p)
        
    return checked_products

@task
def check_google_trademark(apify: ApifyClient, product: dict) -> dict:
    """Query Google via Apify to check for trademark signals."""
    logger = get_run_logger()
    
    if product.get('skip_external_check'):
        return product

    asin = product.get('asin')
    title = product.get('title', '')
    brand = product.get('brand', '')
    
    # Construct query: Focus on the Brand or key phrases in Title + "trademark class 25"
    # Heuristic: If brand is present, check Brand. If not, check first 5 words of title.
    search_term = brand if brand else " ".join(title.split()[:5])
    query = f'"{search_term}" trademark class 25'
    
    logger.info(f"Checking trademark for ASIN {asin}: Query='{query}'")

    run_input = {
        "queries": query, # Changed from list to string based on error
        "resultsPerPage": 5,
        "countryCode": "us",
        "languageCode": "en",
    }

    # Run the actor
    run = apify.actor(APIFY_GOOGLE_SEARCH_ACTOR).call(run_input=run_input)
    
    # Fetch results
    dataset_items = apify.dataset(run["defaultDatasetId"]).list_items().items
    
    # Analyze results
    risk_level = "Low"
    details = []
    
    suspicious_keywords = ["registered trademark", "uspto", "trademarkia", "justia", "live trademark"]
    
    for item in dataset_items:
        organic_results = item.get('organicResults', [])
        for result in organic_results:
            snippet = result.get('description', '').lower()
            title_res = result.get('title', '').lower()
            url = result.get('url', '')
            
            hit = False
            for kw in suspicious_keywords:
                if kw in snippet or kw in title_res:
                    hit = True
                    break
            
            if hit:
                risk_level = "Medium" # Elevate to Medium if any keyword found
                if "uspto.gov" in url or "registered" in title_res:
                    risk_level = "High" # Elevate to High for official sources
                
                details.append({
                    "title": result.get('title'),
                    "url": url,
                    "snippet": result.get('description')
                })

    product['trademark_risk_level'] = risk_level
    product['trademark_details'] = {'google_results': details[:3]} # Store top 3 hits
    product['trademark_last_checked'] = datetime.now().isoformat()
    
    if risk_level == "High":
        product['trademark_recommendation'] = "Do Not List"
    elif risk_level == "Medium":
        product['trademark_recommendation'] = "Manual Review"
    else:
        product['trademark_recommendation'] = "Safe to List"
        
    return product

@task
def update_product_in_supabase(supabase: Client, product: dict):
    """Update the product record with trademark info."""
    logger = get_run_logger()
    
    data = {
        "trademark_risk_level": product.get('trademark_risk_level'),
        "trademark_details": product.get('trademark_details'),
        "trademark_last_checked": product.get('trademark_last_checked'),
        "trademark_recommendation": product.get('trademark_recommendation')
    }
    
    try:
        supabase.table("products").update(data).eq("id", product['id']).execute()
        logger.info(f"Updated ASIN {product['asin']} with risk {data['trademark_risk_level']}")
    except Exception as e:
        logger.error(f"Failed to update ASIN {product['asin']}: {e}")

@flow(name="Trademark Check Flow")
def trademark_check_flow(limit: int = 5):
    logger = get_run_logger()
    logger.info("Starting Trademark Check Flow...")
    
    supabase = get_supabase_client()
    apify = get_apify_client()
    
    # 1. Fetch
    products = fetch_pending_products(supabase, limit)
    if not products:
        logger.info("No products pending trademark check.")
        return

    # 2. Internal Check
    products = check_internal_blacklist(supabase, products)
    
    # 3. External Check & Update Loop
    for p in products:
        updated_p = check_google_trademark(apify, p)
        update_product_in_supabase(supabase, updated_p)

if __name__ == "__main__":
    asyncio.run(trademark_check_flow(limit=3))
