# System A: Amazon Merch-on-Demand T-shirt Scraper

**Production-grade 24/7 self-healing scraping system for competitive intelligence.**

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                     MASTER ORCHESTRATOR                          │
│                    (Prefect Flow - 24/7)                        │
└───────────────────────┬─────────────────────────────────────────┘
                        │
        ┌───────────────┼───────────────┐
        ▼               ▼               ▼
    Phase 1-2       Phase 3-4       Phase 5-6
    ┌─────────┐    ┌─────────┐    ┌─────────┐
    │Discover │    │ Enrich  │    │  Score  │
    │Keywords │───▶│Products │───▶│ Niches  │
    │& Scrape │    │& Check  │    │& Report │
    └─────────┘    └─────────┘    └─────────┘
         │              │              │
         ▼              ▼              ▼
    ┌────────────────────────────────────┐
    │         PostgreSQL Database         │
    │  - products, keywords, filters     │
    │  - niches, scrape_sessions         │
    │  - Distributed locking (pg locks)  │
    └────────────────────────────────────┘
```

---

## Key Features

### 1. **Self-Healing 24/7 Operation**
- **Circuit Breaker**: Auto-stops on failures (3 strikes), CAPTCHA detection → instant open
- **Distributed Lock**: PostgreSQL advisory locks ensure single-instance operation
- **Interruptible Sleep**: 30s chunks for graceful shutdown
- **Exponential Backoff**: Smart retry with increasing delays
- **Health Monitoring**: Error rate tracking, database checks, circuit status

### 2. **Merch by Amazon Detection (3 Methods)**
```javascript
// Method 1: Logo detection
<img alt="Amazon Merch on Demand">

// Method 2: Buy box text
"Ships from and sold by Amazon Merch on Demand"

// Method 3: Description pattern
"Lightweight, Classic fit" + "Double-needle sleeve" + price $13-25
```

### 3. **Trademark Risk Assessment**
- Uses Marker API (markerapi.com) - free 1000/month
- Checks product titles and brands for active US trademarks
- Flags high-risk niches in scoring

### 4. **Google Trends Integration**
- `trendspyg` library for trending keywords
- Seasonal keyword generation (Christmas, Halloween, etc.)
- Evergreen keywords (cats, gaming, coffee, etc.)

### 5. **Intelligent Niche Scoring**
```python
Opportunity Score = 0-100 based on:
- BSR Score (0-40 pts): Lower BSR = higher sales
- Competition Score (0-30 pts): Fewer competitors = easier entry
- Price Score (0-20 pts): $15-25 = optimal range
- Merch Presence (0-10 pts): Validates market
- Trademark Penalty (-50 pts): Avoid legal risk
```

---

## Data Models

### Product Schema
```sql
CREATE TABLE products (
    asin VARCHAR(20) PRIMARY KEY,
    title TEXT NOT NULL,
    brand VARCHAR(255),
    date_first_available TIMESTAMP,
    bsr INTEGER,                    -- Best Seller Rank
    price NUMERIC(10, 2),
    currency VARCHAR(3) DEFAULT 'USD',
    product_url TEXT NOT NULL,
    image_url TEXT,                 -- Thumbnail
    seller VARCHAR(255),
    is_merch_by_amazon BOOLEAN,
    rating NUMERIC(3, 2),
    review_count INTEGER,
    competition_count INTEGER,
    discovery_source VARCHAR(50),   -- keyword_search, filter_discovery, newest_arrivals
    discovered_at TIMESTAMP,
    trademark_status VARCHAR(50),   -- not_checked, no_trademark, active_trademark
    keywords JSONB,                 -- Array of keywords
    enriched_at TIMESTAMP,
    last_updated TIMESTAMP
);
```

---

## System Components

### Core Modules

| File | Purpose | Stability |
|------|---------|-----------|
| `config.py` | Environment-based configuration | STABLE |
| `models.py` | Data models (Product, Keyword, Niche) | STABLE |
| `db.py` | PostgreSQL interface + distributed locking | STABLE |
| `scraper.py` | OpenClaw browser automation | STABLE |
| `trademark.py` | Marker API trademark checker | STABLE |
| `trends.py` | Google Trends + seasonal keywords | STABLE |
| `niche_scorer.py` | Profitability scoring algorithm | STABLE |

### Tasks

| File | Purpose |
|------|---------|
| `tasks/self_healing.py` | Circuit breaker, distributed lock, retry logic |

### Flows

| File | Purpose |
|------|---------|
| `flows/master_orchestrator.py` | Main 24/7 orchestration flow |

---

## Scraping Methods

### 1. **Keyword Search**
```
Base: https://www.amazon.com/s?k={keyword}&i=fashion-novelty-clothing
Newest: &s=date-desc-rank
Seller Filter: &rh=p_6%3AATVPDKIKX0DER  (Amazon.com)
```

### 2. **Filter Discovery**
- Parse Amazon sidebar filters (Theme, Pattern, Occasion, Fit Type)
- CSS selector: `[class*="puis-bold-weight"]` for headings
- Extract filter links and URL parameters

### 3. **Product Enrichment**
Navigate to product pages to get:
- BSR from "Best Sellers Rank"
- Date First Available
- Seller from buy box
- Brand from bylineInfo
- Merch detection (3 methods)

---

## Configuration

All config via environment variables:

```bash
# Database
POSTGRES_HOST=postgres
POSTGRES_PORT=5432
POSTGRES_DB=tshirt_db
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres

# OpenClaw
PYINVOKE_API_URL=http://pyinvoke-api:5000
INVOKE_API_TOKEN=local-dev-token

# Marvin AI
MARVIN_BASE_URL=http://host.docker.internal:8317/v1
MARVIN_API_KEY=devdash-key-1
MARVIN_MODEL=gemini-2.5-flash

# Trademark Checker
MARKER_API_USERNAME=your_username
MARKER_API_PASSWORD=your_password

# Scraper Behavior
SCRAPER_DELAY_MIN=2.0
SCRAPER_DELAY_MAX=5.0
SCRAPER_MAX_PAGES=20
CIRCUIT_BREAKER_THRESHOLD=3
CIRCUIT_BREAKER_RECOVERY=300

# Orchestration
RUN_INTERVAL=3600
ENABLE_24X7=true
```

---

## Deployment

### Prerequisites
```bash
# In Prefect container
pip install trendspyg aiohttp asyncpg psycopg2-binary
```

### Run Single Cycle
```bash
cd /opt/prefect/flows/tshirt_scraper/system_a
python -m flows.master_orchestrator
```

### Deploy to Prefect
```python
from flows.master_orchestrator import master_orchestrator_flow

# Create deployment
master_orchestrator_flow.deploy(
    name="system-a-24x7",
    work_pool_name="default-agent-pool",
    cron="0 * * * *",  # Every hour
    tags=["system-a", "scraper", "production"]
)
```

---

## Operational Flow

### Phase 1: Keyword Discovery
1. Fetch Google Trends (trendspyg)
2. Generate seasonal keywords (based on current month)
3. Add evergreen keywords (animals, hobbies, humor)
4. Store in `keywords` table with priority

### Phase 2: Filter Discovery & Scraping
1. Scrape Amazon sidebar filters (Theme, Pattern, etc.)
2. Get unsearched keywords (priority order)
3. Search "Newest Arrivals" with seller filter
4. Extract product cards from search results
5. Store basic product data

### Phase 3: Product Enrichment
1. Get products where `enriched_at IS NULL`
2. Navigate to product pages
3. Extract BSR, date first available, seller, brand
4. Detect Merch by Amazon (3 methods)
5. Update product records

### Phase 4: Trademark Checking
1. Get products where `trademark_status = 'not_checked'`
2. Call Marker API for brand names
3. Update trademark status
4. Rate limit: 1 request/second

### Phase 5: Niche Scoring
1. Group products by keyword
2. Calculate metrics (avg BSR, median price, competition count)
3. Apply scoring algorithm (0-100)
4. Store in `niches` table

### Phase 6: Quality Gate & Report
1. Generate comprehensive report
2. List top 20 opportunities
3. Price range analysis
4. Recommendations for action
5. Log summary to Prefect

---

## Circuit Breaker States

```
CLOSED ──[3 failures]──▶ OPEN
   ▲                       │
   │                       │ [recovery_timeout]
   │                       ▼
   └───[success]──── HALF_OPEN
```

- **CLOSED**: Normal operation
- **OPEN**: Rejecting requests (5min timeout)
- **HALF_OPEN**: Testing recovery

**Instant OPEN triggers:**
- CAPTCHA detected
- 3+ consecutive failures

---

## Distributed Locking

Uses PostgreSQL advisory locks to ensure single instance:

```python
with DistributedLock(12345678):
    # Only one instance can run this code
    await scrape_products()
```

Lock is automatically released on:
- Normal completion
- Exception/error
- Process termination

---

## Error Handling

### Retry Strategy
```python
# Task-level retries
@task(retries=3, retry_delay_seconds=60)

# Circuit breaker
@with_circuit_breaker(scraper_circuit)

# Exponential backoff
await retry_with_backoff(
    func,
    max_attempts=3,
    base_delay=1.0,
    max_delay=60.0
)
```

### Health Monitoring
```python
health_status = await health_check.get_status()
# {
#   "healthy": true,
#   "error_rate": 0.05,
#   "circuit_state": "closed",
#   "database": true
# }
```

---

## Performance Characteristics

### Rate Limiting
- **Search requests**: 2-5s delay between requests
- **Product enrichment**: 3s delay between products
- **Trademark checks**: 1s delay (API limit)

### Batch Sizes
- **Keywords per cycle**: 10
- **Products enriched per cycle**: 10
- **Trademarks checked per cycle**: 50

### Throughput
At default settings:
- **Products/hour**: ~60-100 (with enrichment)
- **Keywords/cycle**: 10
- **Cycle time**: ~1 hour

### Database Load
- **Connections**: 2-10 (connection pool)
- **Queries/cycle**: ~500-1000
- **Storage**: ~1KB per product

---

## Scaling Considerations

### Horizontal Scaling
❌ **Not recommended** - distributed lock prevents multiple instances

### Vertical Scaling
✅ **Recommended** - increase batch sizes:
```bash
# In config.py or env vars
SCRAPER_MAX_PAGES=50          # More pages per search
ENRICH_BATCH_SIZE=50          # More products per enrichment
```

### Performance Tuning
- **Increase delays** if hitting rate limits
- **Decrease delays** if avoiding CAPTCHA
- **Increase recovery timeout** for longer waits after CAPTCHA

---

## Comparison with System B

| Feature | System A | System B |
|---------|----------|----------|
| **Scraping Engine** | OpenClaw (browser automation) | TBD |
| **Self-Healing** | Circuit breaker + distributed lock | TBD |
| **Trademark Check** | Marker API (1000/mo free) | TBD |
| **Trends** | trendspyg + seasonal | TBD |
| **Niche Scoring** | 0-100 algorithm | TBD |
| **Database** | PostgreSQL | TBD |
| **24/7 Operation** | ✓ (interruptible sleep) | TBD |

---

## Monitoring & Alerts

### Key Metrics
1. **Circuit breaker state** (closed = good)
2. **Error rate** (< 10% = healthy)
3. **Products scraped per cycle**
4. **Trademark checks completed**
5. **Top niche opportunity score**

### Health Check Endpoint
```python
from tasks.self_healing import health_check
status = await health_check.get_status()
```

### Prefect Dashboard
- Flow run logs
- Task retry history
- Execution time per phase

---

## Troubleshooting

### CAPTCHA Detected
```
Circuit breaker → OPEN (instant)
Wait 5 minutes for recovery
Reduce scraping rate if persistent
```

### Database Connection Failed
```
Check POSTGRES_HOST env var
Verify postgres container is running
Check network connectivity
```

### Trademark API Error
```
Verify MARKER_API_USERNAME and MARKER_API_PASSWORD
Check API quota (1000/month)
System continues without trademark checks if disabled
```

### No Keywords Found
```
Check trendspyg installation
Verify internet connectivity for Google Trends
System falls back to seasonal + evergreen keywords
```

---

## Development

### Local Testing
```bash
# Test individual modules
python -c "from system_a.trends import TrendsDiscovery; import asyncio; t = TrendsDiscovery(); print(asyncio.run(t.discover_all()))"

# Test scraper
python -c "from system_a.scraper import OpenClawScraper; import asyncio; async def test(): async with OpenClawScraper() as s: print(await s.navigate('https://amazon.com')); asyncio.run(test())"

# Test database
python -c "from system_a.db import db; import asyncio; asyncio.run(db.init_schema())"
```

### Code Validation
```python
import ast

# All files must parse without errors
for file in ["config.py", "models.py", "db.py", "scraper.py", ...]:
    with open(file) as f:
        ast.parse(f.read())
```

---

## Interface Stability

All modules follow backwards compatibility guarantees:

- **STABLE**: Config keys, data models, database schema
- **Breaking changes**: Require migration path
- **Versioned**: System A v1.0.0

---

## License & Attribution

Built for competitive intelligence in Amazon Merch-on-Demand market.

**Systems Architecture**: Linus Torvalds-inspired approach
- "We don't break userspace" → Stable interfaces
- "Show me the code" → Complete implementation
- Design for 10-year lifespan

---

## FAQ

**Q: Why PostgreSQL advisory locks instead of Redis?**  
A: Already using PostgreSQL, avoid dependency on another service.

**Q: Why not use Scrapy/Beautiful Soup?**  
A: Amazon requires browser automation for dynamic content. OpenClaw provides full Chrome control.

**Q: How to handle CAPTCHA long-term?**  
A: Reduce scraping rate, use residential proxies (not implemented), implement CAPTCHA solving service.

**Q: Can I run multiple instances?**  
A: No - distributed lock prevents this. Scale vertically with larger batch sizes.

**Q: What happens if process crashes?**  
A: PostgreSQL advisory locks auto-release. Next run acquires lock and continues.

---

## Support

For issues, see Prefect logs:
```bash
docker logs prefect-server
```

Circuit breaker status:
```python
from system_a.tasks.self_healing import scraper_circuit
print(scraper_circuit.state)
```

Database health:
```python
from system_a.tasks.self_healing import health_check
import asyncio
asyncio.run(health_check.check_database())
```

---

**Built with systems thinking. Designed to last.**
