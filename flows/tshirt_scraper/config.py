"""Konfiguracja Amazon T-Shirt Scraper."""
import os

# === DATABASE ===
DB_HOST = os.getenv("TSHIRT_DB_HOST", "postgres")
DB_PORT = int(os.getenv("TSHIRT_DB_PORT", "5432"))
DB_NAME = os.getenv("TSHIRT_DB_NAME", "tshirt_db")
DB_USER = os.getenv("TSHIRT_DB_USER", "postgres")
DB_PASSWORD = os.getenv("TSHIRT_DB_PASSWORD", "postgres")
DB_URL = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# === OPENCLAW ===
OPENCLAW_HOST = os.getenv("OPENCLAW_HOST", "clawd")
OPENCLAW_PROFILE = os.getenv("OPENCLAW_PROFILE", "openclaw")

# === MARKETPLACES ===
MARKETPLACES = {
    "com": {
        "domain": "amazon.com",
        "currency": "USD",
        "category_filter": "fashion-novelty-clothing",
        "search_base": "https://www.amazon.com/s",
    },
    "co.uk": {
        "domain": "amazon.co.uk",
        "currency": "GBP",
        "category_filter": "clothing",
        "search_base": "https://www.amazon.co.uk/s",
    },
}

# === SEED KEYWORDS ===
SEED_KEYWORDS = {
    "com": [
        "funny cat t-shirt", "funny dog t-shirt", "programmer t-shirt",
        "dad joke t-shirt", "nurse t-shirt", "teacher t-shirt",
        "fishing t-shirt", "hiking t-shirt", "gym t-shirt",
        "vintage retro t-shirt", "anime t-shirt", "gamer t-shirt",
        "sarcastic t-shirt", "beer t-shirt", "coffee t-shirt",
        "camping t-shirt", "birthday t-shirt", "halloween t-shirt",
    ],
    "co.uk": [
        "funny t-shirt uk", "novelty t-shirt", "dad t-shirt",
        "pub t-shirt", "football t-shirt", "cricket t-shirt",
        "british humour t-shirt", "tea t-shirt", "gardening t-shirt",
    ],
}

# === AMAZON SELLER IDS (for "Sold by Amazon" filter) ===
AMAZON_SELLER_IDS = {
    "com": "ATVPDKIKX0DER",       # Amazon.com
    "co.uk": "A3P5ROKL5A1OLE",    # Amazon.co.uk
}

# === FILTER SECTIONS TO SCRAPE (priority order) ===
FILTER_SECTIONS_PRIORITY = [
    "Themes",
    "Neck Style",
    "Pattern",
    "Fit Type",
    "Sleeve Length",
    "Apparel Material",
    "Occasion",
    "Lifestyle",
    "Activity Type",
    "Special Features",
    "Collar Style",
    "Shirt Form",
]

# === RATE LIMITS ===
RATE_LIMITS = {
    "openclaw": {"page_delay": 4, "keyword_delay": 20, "max_pages": 7},
    "apify": {"batch_size": 50, "cool_off": 2},
    "oxylabs": {"req_per_min": 16, "burst": 5},  # 1000/hr per key = ~16/min
}

# === PYINVOKE API ===
PYINVOKE_API_URL = os.getenv("PYINVOKE_API_URL", "http://pyinvoke-api:5000")
PYINVOKE_API_TOKEN = os.getenv("INVOKE_API_TOKEN", "local-dev-token")
