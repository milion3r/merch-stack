import os
import json
import requests
from datetime import datetime, timedelta
from prefect import flow, task, get_run_logger
from prefect.blocks.system import Secret
from supabase import create_client, Client

# --- Configuration ---
SUPABASE_URL = "https://mlqltnfqzjovjwpvjpbi.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im1scWx0bmZxempvdmp3cHZqcGJpIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc1NTMwOTc2MCwiZXhwIjoyMDcwODg1NzYwfQ.GXQSGsMQOGkyQGaRKri7iDBFvlr7VHu0NURftITIzY8"

RAPIDAPI_KEY = "a89eeaf0camshf2dbbb9d7b18967p10f31bjsne60ec849aa6c"

# API Endpoints
TRADEMARK_LOOKUP_API = {
    "host": "trademark-lookup-api.p.rapidapi.com"
}

USPTO_SEARCH_API = {
    "host": "uspto-trademark-search-api.p.rapidapi.com"
}

def sanitize_search_term(term: str) -> str:
    """
    Sanitize search term for API calls.
    1. Remove special characters that break URL paths (/, :, &, |)
    2. Remove generic clothing terms
    """
    if not term:
        return ""
        
    # Replace special chars with space
    import re
    clean = re.sub(r'[/:\&\|\+\(\)]', ' ', term)
    
    # Remove generic words (case insensitive)
    generics = ['t-shirt', 'tshirt', 'shirt', 'tee', 'apparel', 'clothing', 'gift']
    words = clean.split()
    filtered_words = [w for w in words if w.lower() not in generics]
    
    # If we filtered everything out (e.g. title was just "T-Shirt"), return original sanitized
    if not filtered_words:
        return clean.strip()
        
    return " ".join(filtered_words).strip()

@task
def get_supabase_client() -> Client:
    return create_client(SUPABASE_URL, SUPABASE_KEY)

@task
def fetch_pending_products(supabase: Client, batch_size: int = 50, specific_asins: list = None):
    """
    Fetch products for trademark checking.
    If specific_asins is provided, fetches those regardless of check status.
    Otherwise, fetches products that haven't been checked yet.
    """
    logger = get_run_logger()
    
    query = supabase.table("products").select("*")
    
    if specific_asins:
        logger.info(f"Fetching {len(specific_asins)} specific ASINs...")
        query = query.in_("asin", specific_asins)
    else:
        query = query.is_("trademark_last_checked", "null")
        
    response = query.limit(1000).execute()
    
    products = response.data
    
    logger.info(f"Found {len(products)} products to check.")
    
    # If we have fewer than batch_size, we're done
    if len(products) < batch_size:
        return products
    
    # Otherwise, return first batch
    return products[:batch_size]

@task
def check_internal_blacklist(supabase: Client, products: list):
    """Check against excluded_brands table."""
    logger = get_run_logger()
    checked_products = []
    
    ex_brands_resp = supabase.table("excluded_brands") \
        .select("brand_id, brands(name)") \
        .execute()
    
    excluded_names = set()
    for item in ex_brands_resp.data:
        if item.get('brands') and item['brands'].get('name'):
             excluded_names.add(item['brands']['name'].lower().strip())

    for p in products:
        brand = p.get('brand', '').lower().strip() if p.get('brand') else ''
        if brand and brand in excluded_names:
            p['trademark_risk_level'] = 'Trademarked'
            p['trademark_recommendation'] = 'Do Not List - Internal Blacklist'
            p['trademark_details'] = {'source': 'internal_blacklist', 'brand': brand}
            p['skip_external_check'] = True
        else:
            p['skip_external_check'] = False
        checked_products.append(p)
        
    return checked_products

@task(retries=2, retry_delay_seconds=2)
def check_trademark_rapidapi(product: dict) -> dict:
    """
    Check trademark using RapidAPI with failover logic.
    Priority: USPTO Search API -> Trademark Lookup API -> Manual flag
    """
    logger = get_run_logger()
    
    if product.get('skip_external_check'):
        return product

    asin = product.get('asin')
    title = product.get('title', '')
    # Extract search term
    if brand:
        raw_term = brand
    else:
        # Take first 5 words but filter generics
        raw_term = " ".join(title.split()[:5])
    
    search_term = sanitize_search_term(raw_term)
    
    # If search term is empty or too short after sanitization, use fallback
    if len(search_term) < 3:
        search_term = sanitize_search_term(title) # Try full title
        
    logger.info(f"Checking trademark for ASIN {asin}: '{search_term}' (Raw: '{raw_term}')")

    headers_lookup = {
        "X-RapidAPI-Key": RAPIDAPI_KEY,
        "X-RapidAPI-Host": TRADEMARK_LOOKUP_API["host"]
    }
    
    # Try Trademark Lookup API first (has detailed status info)
    # URL structure: https://host/{keyword}/namesearch/{page}/{count}
    try:
        logger.info(f"Checking Trademark Lookup API for '{search_term}'...")
        
        # URL encode the search term
        import urllib.parse
        encoded_term = urllib.parse.quote(search_term)
        
        url = f"https://{TRADEMARK_LOOKUP_API['host']}/{encoded_term}/namesearch/1/10"
        
        response = requests.get(
            url,
            headers=headers_lookup,
            timeout=10
        )
        
        if response.status_code == 200:
            data = response.json()
            logger.info(f"Trademark Lookup API SUCCESS for {asin}")
            return analyze_lookup_response(product, data, "trademark_lookup")
        elif response.status_code == 429:
            logger.warning(f"Trademark Lookup API rate limit exceeded - trying fallback")
        else:
            logger.error(f"Trademark Lookup API failed with {response.status_code}: {response.text[:200]}")
    except Exception as e:
        logger.error(f"Trademark Lookup API exception: {e}")
    
    # Fallback to USPTO Search API (less detailed but has quota)
    try:
        logger.info(f"Falling back to USPTO Search API for '{search_term}'...")
        
        headers_uspto = {
            "X-RapidAPI-Key": RAPIDAPI_KEY,
            "X-RapidAPI-Host": USPTO_SEARCH_API["host"]
        }
        
        import urllib.parse
        encoded_term = urllib.parse.quote(search_term)
        
        url = f"https://{USPTO_SEARCH_API['host']}/{encoded_term}/registrationsearch/1/10"
        
        response = requests.get(
            url,
            headers=headers_uspto,
            timeout=10
        )
        
        if response.status_code == 200:
            data = response.json()
            logger.info(f"USPTO Search API SUCCESS for {asin}")
            return analyze_uspto_response(product, data, "uspto_registration")
        else:
            logger.error(f"USPTO Search API failed with {response.status_code}: {response.text[:200]}")
    except Exception as e:
        logger.error(f"USPTO Search API exception: {e}")
    
    # All APIs failed - mark for manual review
    logger.error(f"All RapidAPI endpoints failed for {asin}")
    product['trademark_risk_level'] = 'Unknown'
    product['trademark_recommendation'] = 'Manual Review Required - API Failure'
    product['trademark_details'] = {'error': 'All APIs unavailable'}
    product['trademark_last_checked'] = datetime.now().isoformat()
    
    return product

def analyze_uspto_response(product: dict, data: dict, source: str) -> dict:
    """
    Analyze USPTO Registration Search API response.
    
    NOTE: This API only returns basic info (name, registration number).
    It does NOT include status (Live/Dead) or classification info.
    Therefore we use a more conservative approach:
    - If trademark exists with exact match -> flag as Trademarked
    - Assume registration means it's active (conservative approach)
    """
    logger = get_run_logger()
    
    results = data.get('list', [])
    total_results = data.get('totalResults', 0)
    
    # Extract search term
    brand = product.get('brand', '').strip()
    title = product.get('title', '').strip()
    
    if brand:
        search_term = brand.lower()
    else:
        search_term = " ".join(title.split()[:3]).lower()
    
    logger.info(f"USPTO Registration check for: '{search_term}'")
    
    if total_results == 0:
        # No registrations found = SAFE
        product['trademark_risk_level'] = 'Safe'
        product['trademark_recommendation'] = 'Safe to List'
        product['trademark_details'] = {
            'source': source,
            'search_term': search_term,
            'total_matches': 0,
            'note': 'USPTO Search API (basic)'
        }
    else:
        # Check for exact match
        matches = []
        
        for r in results:
            mark_name = r.get('name', '').lower().strip()
            
            # Exact match check
            is_exact_match = (mark_name == search_term or 
                            search_term in mark_name.split() or
                            mark_name in search_term.split())
            
            if is_exact_match:
                matches.append({
                    'name': r.get('name'),
                    'registration_number': r.get('registrationNumber'),
                    'note': 'Status unknown - conservative flag'
                })
        
        if matches:
            # Found registered trademark with exact match = TRADEMARKED (conservative)
            product['trademark_risk_level'] = 'Trademarked'
            product['trademark_recommendation'] = 'Do Not List - Registered Trademark'
            product['trademark_details'] = {
                'source': source,
                'search_term': search_term,
                'total_matches': total_results,
                'exact_matches': len(matches),
                'matches': matches[:3],  # First 3
                'note': 'USPTO Registration API - status/class unknown, flagged conservatively'
            }
        else:
            # No exact matches = SAFE
            product['trademark_risk_level'] = 'Safe'
            product['trademark_recommendation'] = 'Safe to List'
            product['trademark_details'] = {
                'source': source,
                'search_term': search_term,
                'total_matches': total_results,
                'exact_matches': 0,
                'note': 'USPTO Search API - no exact matches'
            }
    
    product['trademark_last_checked'] = datetime.now().isoformat()
    return product


def analyze_lookup_response(product: dict, data: dict, source: str) -> dict:
    """
    Analyze Trademark Lookup API response using BINARY logic (Merch Informer methodology).
    
    Rules:
    1. Only LIVE/REGISTERED trademarks in Class 25 (clothing) count as conflicts
    2. Exact match required (not similarity)
    3. Binary result: Safe (TAK) or Trademarked (NIE)
    """
    logger = get_run_logger()
    
    results = data.get('list', [])
    total_results = data.get('totalResults', 0)
    
    # Extract search term (brand or first 3 words of title)
    brand = product.get('brand', '').strip()
    title = product.get('title', '').strip()
    
    if brand:
        search_term = brand.lower()
    else:
        # Use first 3 words for title-based search
        search_term = " ".join(title.split()[:3]).lower()
    
    logger.info(f"Binary trademark check for: '{search_term}'")
    
    if total_results == 0:
        # No trademarks found = SAFE
        product['trademark_risk_level'] = 'Safe'
        product['trademark_recommendation'] = 'Safe to List'
        product['trademark_details'] = {
            'source': source,
            'search_term': search_term,
            'total_matches': 0,
            'active_conflicts': 0
        }
    else:
        # Check for EXACT match with LIVE/REGISTERED status in Class 25
        active_conflicts = []
        
        for r in results:
            mark_id = r.get('markIdentification', '').lower().strip()
            status = r.get('liveOrDeadStatus', '').lower()
            
            # Check for Class 25 (clothing)
            classifications = r.get('classification', [])
            has_class_25 = False
            for cls in classifications:
                int_codes = cls.get('internationalCode', [])
                if '025' in int_codes or '25' in int_codes:
                    has_class_25 = True
                    break
            
            # Exact match check
            is_exact_match = (mark_id == search_term or 
                            search_term in mark_id.split() or
                            mark_id in search_term.split())
            
            # Active status check (LIVE)
            is_active = 'live' in status
            
            if is_exact_match and is_active and has_class_25:
                active_conflicts.append({
                    'mark': r.get('markIdentification'),
                    'serial': r.get('serialNumber'),
                    'status': r.get('status'),
                    'filing_date': r.get('filingDate')
                })
        
        if active_conflicts:
            # Found active trademark = TRADEMARKED (NIE)
            product['trademark_risk_level'] = 'Trademarked'
            product['trademark_recommendation'] = 'Do Not List - Active Trademark'
            product['trademark_details'] = {
                'source': source,
                'search_term': search_term,
                'total_matches': total_results,
                'active_conflicts': len(active_conflicts),
                'conflicts': active_conflicts[:3]  # Store top 3
            }
            logger.warning(f"TRADEMARKED: Found {len(active_conflicts)} active conflicts for '{search_term}'")
        else:
            # No active conflicts = SAFE (TAK)
            product['trademark_risk_level'] = 'Safe'
            product['trademark_recommendation'] = 'Safe to List'
            product['trademark_details'] = {
                'source': source,
                'search_term': search_term,
                'total_matches': total_results,
                'active_conflicts': 0,
                'note': 'No active trademarks in Class 25 found'
            }
            logger.info(f"SAFE: No active Class 25 conflicts for '{search_term}'")
    
    product['trademark_last_checked'] = datetime.now().isoformat()
    return product

@task(cache_policy=None)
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

@flow(name="RapidAPI Trademark Check Flow")
def rapidapi_trademark_check_flow(batch_size: int = 50, specific_asins: list = None):
    """
    Trademark check flow.
    
    Args:
        batch_size: Number of products to check per run (default: 50)
        specific_asins: Optional list of ASINs to check specifically
    """
    logger = get_run_logger()
    logger.info(f"Starting RapidAPI Trademark Check Flow (batch_size={batch_size})...")
    
    supabase = get_supabase_client()
    
    # 1. Fetch batch of products
    products = fetch_pending_products(supabase, batch_size, specific_asins)
    if not products:
        logger.info("No products to check.")
        return []

    # 2. Internal Check
    products = check_internal_blacklist(supabase, products)
    
    # 3. External Check & Update Loop
    processed_products = []
    for p in products:
        updated_p = check_trademark_rapidapi(p)
        update_product_in_supabase(supabase, updated_p)
        processed_products.append(updated_p)
    
    logger.info(f"Completed trademark check for {len(processed_products)} products.")
    return processed_products

if __name__ == "__main__":
    # For manual testing
    rapidapi_trademark_check_flow(batch_size=3)
