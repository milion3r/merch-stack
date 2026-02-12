"""System B — Configuration.
Autonomiczny system scrapowania Amazon Merch T-shirts 24/7.
"""
import os

# ── Database ──────────────────────────────────────────────────
DB_HOST = os.getenv("TSHIRT_DB_HOST", "postgres")
DB_PORT = int(os.getenv("TSHIRT_DB_PORT", "5432"))
DB_NAME = os.getenv("TSHIRT_DB_NAME", "tshirt_db")
DB_USER = os.getenv("TSHIRT_DB_USER", "postgres")
DB_PASSWORD = os.getenv("TSHIRT_DB_PASSWORD", "postgres")
DB_URL = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# ── OpenClaw API ──────────────────────────────────────────────
OPENCLAW_API_URL = os.getenv("PYINVOKE_API_URL", "http://pyinvoke-api:5000")
OPENCLAW_API_TOKEN = os.getenv("INVOKE_API_TOKEN", "local-dev-token")
OPENCLAW_PROFILE = os.getenv("OPENCLAW_PROFILE_B", "openclaw-b")  # isolated browser profile

# ── AI Gateway (Marvin) ──────────────────────────────────────
AI_GATEWAY_URL = os.getenv("AI_GATEWAY_URL", "http://host.docker.internal:8317/v1")
AI_GATEWAY_KEY = os.getenv("AI_GATEWAY_KEY", "devdash-key-1")
AI_MODEL = os.getenv("AI_MODEL", "gemini-2.5-flash")

# ── Trademark (free — blacklist + heuristic) ─────────────────
# No API needed — uses built-in brand blacklist + pattern detection

# ── Amazon Marketplace ───────────────────────────────────────
MARKETPLACES = {
    "com": {
        "domain": "amazon.com",
        "currency": "USD",
        "category": "fashion-novelty-clothing",
        "search_base": "https://www.amazon.com/s",
        "seller_id": "ATVPDKIKX0DER",
    },
    "co.uk": {
        "domain": "amazon.co.uk",
        "currency": "GBP",
        "category": "clothing",
        "search_base": "https://www.amazon.co.uk/s",
        "seller_id": "A3P5ROKL5A1OLE",
    },
}

# ── Scraping Parameters ──────────────────────────────────────
PAGE_DELAY = 4          # seconds between page loads
FILTER_DELAY = 10       # seconds between filter changes
KEYWORD_DELAY = 15      # seconds between keywords
ENRICHMENT_DELAY = 4    # seconds between product detail pages
MAX_PAGES_PER_FILTER = 2
MAX_FILTERS_PER_RUN = 60

# ── Filter Sections (priority order) ─────────────────────────
PRIORITY_SECTIONS = [
    "Themes", "Pattern", "Occasion", "Neck Style", "Fit Type",
    "Sleeve Length", "Apparel Material", "Activity Type",
    "Special Features", "Lifestyle", "Collar Style", "Shirt Form",
]

# ── Seed Keywords ─────────────────────────────────────────────
SEED_KEYWORDS = [
    "graphic t shirt", "funny t shirt", "vintage t shirt",
    "anime t shirt", "gamer t shirt", "retro t shirt",
    "sarcastic t shirt", "dad joke t shirt", "nurse t shirt",
    "camping t shirt", "fishing t shirt", "birthday t shirt",
]

# ── Merch Detection Thresholds ────────────────────────────────
MERCH_PRICE_MIN = 12.00
MERCH_PRICE_MAX = 26.00

# ── Circuit Breaker ──────────────────────────────────────────
CB_FAILURE_THRESHOLD = 3
CB_RECOVERY_SECONDS = 300
CB_CAPTCHA_MULTIPLIER = 2

# ── Orchestrator ─────────────────────────────────────────────
ORCHESTRATOR_CYCLE_PAUSE = 1800     # 30 min between cycles
ORCHESTRATOR_LOCK_ID = 73572       # different from existing system (73571)
HEALTH_CHECK_INTERVAL = 600         # 10 min
