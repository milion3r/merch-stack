"""Scraping configuration — all from env vars."""
import os


RAPIDAPI_HOST = os.getenv("RAPIDAPI_HOST", "amazon-data-scraper-api3.p.rapidapi.com")
RAPIDAPI_URL = f"https://{RAPIDAPI_HOST}/queries"

# All keys comma-separated (merge RAPIDAPI_KEYS + RAPIDAPI_KEYS_DEV)
_keys_main = [k.strip() for k in os.getenv("RAPIDAPI_KEYS", "").split(",") if k.strip()]
_keys_dev = [k.strip() for k in os.getenv("RAPIDAPI_KEYS_DEV", "").split(",") if k.strip()]
RAPIDAPI_KEYS = list(dict.fromkeys(_keys_main + _keys_dev))  # deduplicate, preserve order

# Rate limiting
# Rate limiting — with 8 keys, each supports ~30 req/min via RapidAPI
# Total budget: 8 keys × 30 = 240/min, use 60 (conservative, leaves headroom for concurrent flows)
RATE_LIMIT_PER_MIN = int(os.getenv("SCRAPING_RATE_LIMIT_PER_MIN", "60"))
MAX_RETRIES = int(os.getenv("SCRAPING_MAX_RETRIES", "3"))
TIMEOUT_SECONDS = int(os.getenv("SCRAPING_TIMEOUT_SECONDS", "60"))
CACHE_TTL = int(os.getenv("SCRAPING_CACHE_TTL_SECONDS", "3600"))

# Defaults
DEFAULT_DOMAIN = os.getenv("SCRAPING_DEFAULT_DOMAIN", "com")
DEFAULT_MARKETPLACE = DEFAULT_DOMAIN

# Amazon seller ID for "Sold by Amazon.com" (Merch products)
AMAZON_SELLER_ID = "ATVPDKIKX0DER"

# DB (reuse from tshirt_scraper)
DB_HOST = os.getenv("TSHIRT_DB_HOST", "postgres")
DB_PORT = int(os.getenv("TSHIRT_DB_PORT", "5432"))
DB_NAME = os.getenv("TSHIRT_DB_NAME", "tshirt_db")
DB_USER = os.getenv("TSHIRT_DB_USER", "postgres")
DB_PASSWORD = os.getenv("TSHIRT_DB_PASSWORD", "postgres")

# Bestseller node IDs
BESTSELLER_NODES = {
    "clothing": "7141123011",
    "novelty_tshirts": "9056921011",
    "mens_tshirts": "2476517011",
    "womens_tshirts": "2368365011",
}
