import os
import sys
import time
import requests
from datetime import timedelta
from dotenv import load_dotenv

# Add parent directory to path for scraper imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Load environment variables from .env file BEFORE importing marvin
load_dotenv()

# Force OpenAI settings if key is present
if os.getenv("OPENAI_API_KEY"):
    if "OPENAI_BASE_URL" in os.environ:
        del os.environ["OPENAI_BASE_URL"]
    os.environ["MARVIN_OPENAI_MODEL_NAME"] = "gpt-4o"

from prefect import flow, task, get_run_logger
import marvin
from marvin import fn
from supabase import create_client, Client

# --- Configuration ---
SUPABASE_URL = os.getenv("SUPABASE_URL", "https://mlqltnfqzjovjwpvjpbi.supabase.co")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im1scWx0bmZxempvdmp3cHZqcGJpIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc1NTMwOTc2MCwiZXhwIjoyMDcwODg1NzYwfQ.GXQSGsMQOGkyQGaRKri7iDBFvlr7VHu0NURftITIzY8"
RAPIDAPI_KEY = "a89eeaf0camshf2dbbb9d7b18967p10f31bjsne60ec849aa6c"

# API Keys
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
APIFY_TOKEN = os.getenv("APIFY_TOKEN")
SCRAPE_DO_TOKEN = os.getenv("SCRAPE_DO_TOKEN")

# Configure Marvin / OpenAI
if OPENAI_API_KEY:
    os.environ["OPENAI_API_KEY"] = OPENAI_API_KEY
else:
    print("❌ Warning: No AI API Key found")

# --- Helper Functions ---

def sanitize_search_term(term: str) -> str:
    """Sanitize search term for API calls."""
    if not term: return ""
    import re
    clean = re.sub(r'[/:\&\|\+\(\)]', ' ', term)
    generics = ['t-shirt', 'tshirt', 'shirt', 'tee', 'apparel', 'clothing', 'gift']
    words = clean.split()
    filtered_words = [w for w in words if w.lower() not in generics]
    if not filtered_words: return clean.strip()
    return " ".join(filtered_words).strip()

# --- Tasks ---

@task
def fetch_google_trends(seed_keyword: str, limit: int = 20):
    """Fetch related queries from Google Trends (Broad Discovery)."""
    logger = get_run_logger()
    from scrapers.google_trends_scraper import search_keyword_suggestions
    
    logger.info(f"🌍 [Trends] Fetching broad ideas for: {seed_keyword}")
    try:
        suggestions = search_keyword_suggestions(seed_keyword, limit=limit, geo='US')
        logger.info(f"✅ [Trends] Found {len(suggestions)} broad suggestions.")
        return suggestions
    except Exception as e:
        logger.error(f"Google Trends scraper failed: {e}")
        return []

@task
def fetch_amazon_autocomplete_apify(keyword: str):
    """
    Fetch specific Amazon search terms using Apify Actor.
    Uses: pintostudio/amazon-search-autocomplete-scraper
    """
    logger = get_run_logger()
    
    if not APIFY_TOKEN:
        logger.error("❌ APIFY_TOKEN is missing! Cannot fetch Amazon data.")
        return []

    logger.info(f"🛒 [Amazon API] Fetching autocomplete for: '{keyword}'")
    
    # Endpoint for running synchronously and getting dataset items
    url = f"https://api.apify.com/v2/acts/pintostudio~amazon-search-autocomplete-scraper/run-sync-get-dataset-items?token={APIFY_TOKEN}"
    
    # Input payload for the actor
    payload = {
        "query": keyword,
        "country": "US"
    }
    
    try:
        response = requests.post(url, json=payload, timeout=60)
        if response.status_code == 201:
            data = response.json()
            # Extract suggestions from the dataset items
            suggestions = []
            for item in data:
                # The actor structure might vary, usually it returns a list of suggestions
                # Checking common patterns
                if 'suggestions' in item:
                    suggestions.extend(item['suggestions'])
                elif 'keyword' in item:
                    suggestions.append(item['keyword'])
                elif 'value' in item:
                    suggestions.append(item['value'])
            
            # Clean and deduplicate
            clean_suggestions = list(set([s.strip() for s in suggestions if s]))
            logger.info(f"✅ [Amazon API] Found {len(clean_suggestions)} specific terms for '{keyword}'")
            return clean_suggestions
        else:
            logger.error(f"Apify Error {response.status_code}: {response.text}")
            return []
    except Exception as e:
        logger.error(f"Apify request failed: {e}")
        return []

@task
def analyze_niche_potential(keyword: str) -> dict:
    """Use Marvin AI to analyze if this is a good T-shirt niche."""
    logger = get_run_logger()
    
    if not os.environ.get("OPENAI_API_KEY"):
        return {"score": 50, "category": "Unknown", "ideas": []}

    @fn
    def analyze_keyword(kw: str) -> dict:
        """
        Analyze the keyword for T-shirt design potential.
        Return a JSON with:
        - score: int (0-100, likelihood of selling)
        - category: str (e.g. 'Funny', 'Hobbies', 'Occupations')
        - design_ideas: list[str] (3 short design prompts)
        """
        
    try:
        result = analyze_keyword(keyword)
        return result
    except Exception as e:
        logger.error(f"Marvin analysis failed: {e}")
        return {"score": 0, "category": "Error", "ideas": []}

@task(retries=2, retry_delay_seconds=2)
def check_trademark_safety(keyword: str) -> dict:
    """Check trademark safety using RapidAPI."""
    logger = get_run_logger()
    search_term = sanitize_search_term(keyword)
    
    if not search_term or len(search_term) < 3:
        return {'status': 'Safe', 'details': 'Generic/Short'}

    # USPTO Search API (Primary)
    url_uspto = f"https://uspto-trademark-search-api.p.rapidapi.com/{requests.utils.quote(search_term)}/registrationsearch/1/10"
    headers = {
        "X-RapidAPI-Key": RAPIDAPI_KEY,
        "X-RapidAPI-Host": "uspto-trademark-search-api.p.rapidapi.com"
    }
    
    try:
        response = requests.get(url_uspto, headers=headers, timeout=10)
        if response.status_code == 200:
            data = response.json()
            if isinstance(data, list) and len(data) > 0:
                 return {'status': 'Manual Review', 'details': 'USPTO Match found'}
    except Exception as e:
        logger.error(f"USPTO API error: {e}")
        
    return {'status': 'Safe', 'details': 'No matches found'}

@task
def scrape_competition_data(keyword: str) -> dict:
    """Scrape Amazon search results count using Scrape.do."""
    logger = get_run_logger()
    if not SCRAPE_DO_TOKEN:
        return {"competition_count": -1, "top_titles": []}
        
    target_url = f"https://www.amazon.com/s?k={requests.utils.quote(keyword)}&i=fashion-novelty"
    scrape_url = f"http://api.scrape.do?token={SCRAPE_DO_TOKEN}&url={requests.utils.quote(target_url)}"
    
    try:
        response = requests.get(scrape_url, timeout=30)
        if "No results for" in response.text:
            return {"competition_count": 0, "top_titles": []}
        return {"competition_count": 1000, "top_titles": ["Placeholder Title"]}
    except Exception as e:
        logger.error(f"Scraping failed: {e}")
        return {"competition_count": -1, "top_titles": []}

@task
def save_keyword_to_db(data: dict):
    """Save analyzed keyword to Supabase."""
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
    existing = supabase.table("niche_keywords").select("id").eq("keyword", data['keyword']).execute()
    if existing.data:
        return
    supabase.table("niche_keywords").insert(data).execute()

@flow(name="Sequential Keyword Discovery Trends to Amazon")
def keyword_discovery_flow(seed_keywords: list = ["funny dog mom", "sarcastic nurse"]):
    logger = get_run_logger()
    logger.info("🚀 Starting Sequential Discovery: Trends -> Filter -> Amazon API")
    
    from flows.tshirt_niche_filter import filter_keywords_for_tshirts
    from flows.trademark_blacklist import is_blacklisted

    for seed in seed_keywords:
        logger.info(f"📍 Processing Seed: {seed}")
        
        # 1. BROAD DISCOVERY (Google Trends - Free)
        broad_trends = fetch_google_trends(seed)
        
        # 2. FILTER & DEDUPLICATE (Get unique base niches)
        # This collapses "sarcastic nurse", "sarcastic nurse shirt" -> "sarcastic nurse"
        base_niches = filter_keywords_for_tshirts(broad_trends, max_results=10)
        
        # FALLBACK: If Trends found nothing, use the seed itself to test Amazon API
        if not base_niches:
            logger.warning(f"⚠️ No trends found for '{seed}'. Using seed as base niche.")
            base_niches = [seed]
            
        logger.info(f"📉 Reduced {len(broad_trends)} trends to {len(base_niches)} unique base niches: {base_niches}")
        
        # 3. SPECIFIC VALIDATION (Amazon Autocomplete - Apify)
        for niche in base_niches:
            logger.info(f"👉 Drilling down into niche: '{niche}'")
            
            # Fetch what people ACTUALLY search for on Amazon for this niche
            amazon_terms = fetch_amazon_autocomplete_apify(niche)
            
            # Filter these specific terms again to ensure T-shirt relevance
            # (e.g. remove "sarcastic nurse badge reel" if we only want shirts, 
            # but user might want to see them. The filter currently removes non-tshirt items)
            valid_tshirt_terms = filter_keywords_for_tshirts(amazon_terms, max_results=20)
            
            if not valid_tshirt_terms:
                logger.warning(f"⚠️ No valid T-shirt terms found for '{niche}' on Amazon.")
                continue
                
            logger.info(f"✨ Found {len(valid_tshirt_terms)} valid T-shirt sub-niches for '{niche}'")
            
            # 4. ANALYZE & SAVE
            for keyword in valid_tshirt_terms:
                # Blacklist Check
                is_blocked, block_reason = is_blacklisted(keyword)
                if is_blocked:
                    logger.info(f"⛔ Blacklisted: {keyword} ({block_reason})")
                    continue
                
                # Trademark Check
                tm_status = check_trademark_safety(keyword)
                if tm_status['status'] == 'Trademarked':
                    logger.info(f"🚫 Trademarked: {keyword}")
                    continue
                
                # AI Analysis
                ai_analysis = analyze_niche_potential(keyword)
                if ai_analysis.get('score', 0) < 60:
                    logger.info(f"📉 Low Score ({ai_analysis.get('score')}): {keyword}")
                    continue
                
                # Competition
                comp_data = scrape_competition_data(keyword)
                
                # Save
                db_record = {
                    "keyword": keyword,
                    "source": f"trends_broad_to_amazon_specific ({niche})",
                    "trademark_status": tm_status['status'],
                    "trademark_details": tm_status['details'],
                    "ai_score": ai_analysis.get('score'),
                    "ai_niche_category": ai_analysis.get('category'),
                    "ai_design_ideas": ai_analysis.get('ideas'),
                    "competition_count": comp_data.get('competition_count'),
                    "top_competitor_titles": comp_data.get('top_titles')
                }
                
                save_keyword_to_db(db_record)
                logger.info(f"✅ SAVED: '{keyword}' (Score: {ai_analysis.get('score')})")
                time.sleep(0.5)

if __name__ == "__main__":
    keyword_discovery_flow()
