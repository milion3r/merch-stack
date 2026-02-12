# System B — Autonomous Amazon Merch T-Shirt Scraper

## 🎯 Overview
Complete 24/7 self-healing system for discovering profitable Amazon Merch on Demand t-shirt niches.

## 📐 Architecture
```
system_b/
├── config.py              # All configuration (DB, OpenClaw, API keys, thresholds)
├── models.py              # Pydantic models (Product, NicheAnalysis, ScrapeRun)
├── db.py                  # PostgreSQL client (sb_products, sb_niches, sb_runs tables)
├── scraper.py             # OpenClaw scraping engine (search, filters, enrich, Merch detect)
├── trademark.py           # Marker API trademark checker (USPTO, free 1000/month)
├── trends.py              # Google Trends via trendspyg (trending keywords discovery)
├── niche_scorer.py        # Opportunity scoring algorithm (BSR + competition + Merch + TM)
├── flows/
│   └── master_orchestrator.py  # Single 24/7 Prefect flow (6 phases per cycle)
├── tasks/
│   └── self_healing.py    # Circuit breaker, retry, advisory lock, health check
└── README.md
```

## 🔄 6-Phase Pipeline (per cycle)

| Phase | Name | Description |
|-------|------|-------------|
| 1 | Keyword Discovery | Seed keywords + Google Trends (trendspyg) |
| 2 | Filter Scraping | Discover Amazon sidebar filters → scrape each systematically |
| 2b | Keyword Scraping | Newest Arrivals for trend-based keywords |
| 3 | Enrichment | BSR, Date First Available, seller, brand, **Merch detection** (3 methods) |
| 4 | Trademark Check | Marker API (USPTO) — check titles/brands for active trademarks |
| 5 | Niche Scoring | Opportunity = f(demand, merch_ratio, competition, TM_risk) |
| 6 | Report | Stats, health check, quality gate |

## 👕 Merch by Amazon Detection (3 methods)
1. **Logo** — `<img alt="Amazon Merch on Demand">` on product page
2. **Seller** — "Ships from and sold by Amazon Merch on Demand" in buy box
3. **Description** — "Lightweight, Classic fit" + "Double-needle sleeve" + price $13-25

## ⚖️ Trademark Checking
- **Marker API** (markerapi.com) — free 1000 searches/month
- Checks product titles and brand names against USPTO active trademarks
- Status: `clear` / `risky` / `unchecked` / `error`
- Smart extraction: skips generic words, checks meaningful terms

## 🛡️ Self-Healing Features
- **Circuit Breaker**: 3 failures → OPEN, CAPTCHA → instant OPEN (2x recovery)
- **Distributed Lock**: PostgreSQL `pg_try_advisory_lock(73572)` — single orchestrator
- **Interruptible Sleep**: 30s chunks (doesn't block Prefect worker)
- **Auto-Retry**: Exponential backoff (5s, 10s, 20s)
- **Health Check**: DB + OpenClaw + AI gateway monitoring
- **Run Logging**: Every cycle logged to `sb_runs` table

## 📊 Niche Scoring Formula
```
opportunity = demand + bought_bonus + merch_bonus - comp_penalty - review_penalty - tm_penalty

Where:
  demand (0-90):     based on avg BSR (lower = better)
  bought_bonus (0-30): from "bought in past month" signals
  merch_bonus (0-20):  higher merch_ratio = validated market
  comp_penalty (0-50): more competition = harder
  review_penalty (0-20): high avg reviews = barrier to entry
  tm_penalty (0-30):    trademark risks reduce score
```

## 🚀 Usage
```python
# Quick test (5 filters, 3 keywords, 5 enrichments)
from flows.tshirt_scraper.system_b.flows.master_orchestrator import quick_test
quick_test(marketplace="com")

# Full 24/7 run (60 filters per cycle, continuous)
from flows.tshirt_scraper.system_b.flows.master_orchestrator import master_orchestrator
master_orchestrator(marketplace="com", max_filters=60, cycles=999)
```

## 📦 Data Fields (per product)
ASIN, title, brand, seller, date_first_available, BSR, bsr_category, price, currency,
product_url, **image_url (thumbnail)**, rating, review_count, bought_past_month,
**is_merch**, **merch_signals[]**, **trademark_status**, **trademark_matches[]**,
discovery_source, keywords[], competition_count, niche_score

## 🗄️ Database Tables
- `sb_products` — all products with full data
- `sb_niches` — keyword/niche opportunity scores
- `sb_runs` — scraping run logs

## ⚙️ Environment Variables
| Variable | Default | Description |
|----------|---------|-------------|
| TSHIRT_DB_HOST | postgres | Database host |
| PYINVOKE_API_URL | http://pyinvoke-api:5000 | OpenClaw API |
| INVOKE_API_TOKEN | local-dev-token | API auth token |
| AI_GATEWAY_URL | http://host.docker.internal:8317/v1 | AI gateway |
