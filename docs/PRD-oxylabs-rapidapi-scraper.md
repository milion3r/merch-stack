# PRD: Oxylabs Amazon Scraper via RapidAPI

> Product Requirements Document — integracja Oxylabs API przez darmowy tier RapidAPI z naszym Prefect scraping ekosystemem.

---

## 1. Kontekst i Cel

### Problem
Nasz obecny scraping Amazon opiera się na OpenClaw + Chromium na Raspberry Pi (System B: 1772 produkty). To działa, ale:
- **Wolne** — browser automation, 1 request na raz, ~3s/product
- **Fragile** — CAPTCHA, blocking, zależność od Chromium
- **Kosztowne per-ASIN** — BSR wymaga odwiedzenia każdej strony produktu osobno (~3s/ASIN), pricing/sellers niezaimplementowane w scraperze
- **Ryzykowne** — IP SIM karty może zostać zbanowane

### Rozwiązanie
Oxylabs Amazon Scraper API dostępny **za darmo** przez RapidAPI:
- **500,000 requestów/miesiąc** (darmowy tier)
- **1,000 req/godzinę** rate limit
- **10 GB bandwidth/miesiąc**
- **Parsed JSON** — strukturalne dane, zero parsowania HTML
- **Anti-bot bypassed** — Oxylabs zarządza proxy i rotacją

### Wartość Biznesowa
- **48 produktów z jednego requestu** search vs ~15/min z OpenClaw
- **BSR, pricing, sellers** — dane niedostępne z browser scraping
- **Niche validation** — automatyczna ocena opłacalności niszy
- **Competitor monitoring** — śledzenie zmian cen/BSR konkurencji
- **Google Trends** — walidacja trendów bez trendspyg library

---

## 2. Zweryfikowane API — Wyniki Testów (2026-02-13)

### Endpoint
```
POST https://amazon-data-scraper-api3.p.rapidapi.com/queries
Headers:
  x-rapidapi-host: amazon-data-scraper-api3.p.rapidapi.com
  x-rapidapi-key: <RAPIDAPI_KEY>
  Content-Type: application/json
```

### Dostępne Sources (potwierdzone testami)

| Source | Status | Opis | Dane |
|--------|--------|------|------|
| `amazon_search` | ✅ OK | Keyword search | 48 prod/page, ASIN, title, price, rating, URL, image |
| `amazon_product` | ✅ OK | Product details by ASIN | Title, price, rating, BSR, specs, images, variations |
| `amazon_pricing` | ✅ OK | All offers for ASIN | Pricing entries, sellers, conditions |
| `amazon_bestsellers` | ✅ OK | Category bestsellers | 50 prod/page, rank, title, price, URL |
| `amazon_sellers` | ⚠️ 613 | Seller details | Status 613 — nie działa na RapidAPI free tier. Ignorować, seller data częściowo dostępna z amazon_pricing. |
| `amazon` (generic) | ✅ OK | Any Amazon URL | Full page parse (needs `url` param) |
| `google_search` | ✅ OK | Google SERP | Organic results, snippets |
| `google_trends_explore` | ⚠️ PARTIAL | Google Trends | Parsed JSON działa ale context params (date_from/to) zwracają 400. Niektóre zapytania zwracają raw HTML zamiast parsed. |
| `google_suggest` | ✅ OK | Autocomplete | Keyword suggestions |
| `google_ads` | ✅ OK | Google Ads | Ad listings |
| `google_shopping_search` | ✅ OK | Google Shopping | Product comparisons |
| `amazon_reviews` | ❌ NO | Reviews | Unsupported in free tier |
| `amazon_questions` | ❌ NO | Q&A | Unsupported in free tier |

### Limity i Quota
```
Plan: Basic (Free) $0/month
Requests:     500,000 / month (hard limit)
Rate:         1,000 / hour (~16.6/min)
Bandwidth:    10 GB / month (+$0.001/MB over)
Reset:        ~28 days from activation
```

### Kluczowe Payloady (przetestowane)

```python
# 1. Search produktów
{"source": "amazon_search", "domain": "com", "query": "funny cat t-shirt",
 "start_page": 1, "pages": 1, "parse": True}
# → 48 organic results per page

# 2. Detale produktu (BSR!)
{"source": "amazon_product", "query": "B09SWW583J", "domain": "com",
 "geo_location": "90210", "parse": True}
# → title, price, rating, BSR, manufacturer, images, specs

# 3. Pricing/Offers
{"source": "amazon_pricing", "query": "B09SWW583J", "domain": "com", "parse": True}
# → all seller offers, conditions, prices

# 4. Bestsellers (UWAGA: query = numeric node ID, NIE nazwa kategorii!)
{"source": "amazon_bestsellers", "domain": "com", "query": "7141123011",
 "start_page": 1, "parse": True, "render": "html"}
# → 50 ranked products per page. Node IDs: 7141123011=Clothing, 9056921011=Novelty T-Shirts

# 5. Google Trends (⚠️ PARTIAL: parsed działa ale context params nie, czasem zwraca raw HTML)
{"source": "google_trends_explore", "query": "cat t-shirt"}
# → interest_over_time, related_queries, breakdown_by_region (jeśli parse działa)
# → raw HTML (jeśli parse nie działa — trzeba obsłużyć fallback)

# 6. Generic URL
{"source": "amazon", "url": "https://www.amazon.com/dp/B09SWW583J", "parse": True}
```

---

## 3. Architektura

### 3.1 Fallback Chain (priorytet)

```
┌──────────────────────────────────────────────────────────┐
│              SCRAPING FALLBACK CHAIN                      │
├──────────────────────────────────────────────────────────┤
│                                                          │
│  1. 🆓 RapidAPI/Oxylabs (FREE, 500k/mo)                │
│     └─ amazon_search, amazon_product, amazon_pricing     │
│     └─ google_trends_explore, google_suggest             │
│     └─ Limit: 1000 req/hr                                │
│              ↓ fallback (quota exceeded / rate limited)   │
│  2. 📱 OpenClaw + SIM Proxy (FREE, unlimited)           │
│     └─ Browser automation na Pi                          │
│     └─ Przez SOCKS5 proxy (SIM IP)                       │
│     └─ Wolniejsze ale bez limitu                         │
│              ↓ fallback (Pi offline / CAPTCHA)            │
│  3. 💰 Oxylabs Direct API (PAID, $49+/mo)              │
│     └─ Tylko jeśli naprawdę potrzebne                    │
│     └─ reviews, questions, sellers                       │
│                                                          │
└──────────────────────────────────────────────────────────┘
```

### 3.2 System Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                         Docker Stack                             │
│  ┌─────────────────────┐     ┌─────────────────────────────┐   │
│  │   Prefect Server    │     │     Prefect Worker           │   │
│  │   :4200             │     │  ┌─────────────────────┐     │   │
│  │                     │     │  │ oxylabs_client.py    │     │   │
│  │   Schedules &       │────→│  │ - RapidAPI adapter   │     │   │
│  │   Orchestration     │     │  │ - Rate limiter       │     │   │
│  │                     │     │  │ - Quota tracker      │     │   │
│  └─────────────────────┘     │  │ - Fallback logic     │     │   │
│                              │  └──────────┬──────────┘     │   │
│  ┌─────────────────────┐     │             │                │   │
│  │   PostgreSQL :5432  │     │  ┌──────────▼──────────┐     │   │
│  │   - products        │←────│  │ Prefect Flows        │     │   │
│  │   - niche_analysis  │     │  │ - niche_validation   │     │   │
│  │   - tracking        │     │  │ - competitor_monitor  │     │   │
│  │   - quota_usage     │     │  │ - trend_discovery    │     │   │
│  └─────────────────────┘     │  │ - daily_enrichment   │     │   │
│                              │  └──────────────────────┘     │   │
│  ┌─────────────────────┐     └─────────────────────────────┘   │
│  │   Grafana :3000     │                                       │
│  │   - Quota dashboard │                                       │
│  │   - Scraping stats  │                                       │
│  └─────────────────────┘                                       │
└──────────────────────────────────────────────────────────────────┘
            │                              │
            │ API calls                    │ SSH/PyInvoke (fallback)
            ▼                              ▼
  ┌──────────────────┐          ┌──────────────────────┐
  │  RapidAPI Cloud   │          │  Pi "clawd"           │
  │  (Oxylabs proxy)  │          │  OpenClaw + Chromium  │
  │  500k req/mo FREE │          │  SIM Proxy :1080      │
  └──────────────────┘          └──────────────────────┘
```

### 3.3 Quota Budget (per key: 500k req/mo + 10GB bandwidth)

> ⚠️ Competition check wymaga 2 requestów (strona 4 + ewentualny fallback na stronę 1).
> Competitor monitoring: amazon_product + amazon_pricing = 2 req/ASIN.
> Każdy flow ma **dedykowany klucz** — budżet per key, nie współdzielony.

| Workflow | Key (suffix) | Frequency | Req/run | Monthly | % Key Quota | ~BW/run |
|----------|-------------|-----------|---------|---------|-------------|---------|
| Niche Discovery | KEY_1 `c8d60e51` | 1x/day | ~70 | 2,100 | 0.4% | ~5 MB |
| Niche Enrichment | KEY_1 `c8d60e51` | 1x/day | ~100 | 3,000 | 0.6% | ~7 MB |
| Competitor Monitoring | KEY_2 `bdbd5149` | 2x/day | ~100 | 6,000 | 1.2% | ~15 MB |
| Trend Discovery | KEY_3 `29a07c93` | 1x/day | ~40 | 1,200 | 0.24% | ~3 MB |
| Bestseller Scan | KEY_4 `8532ac85` | 1x/week | ~20 | 80 | 0.02% | ~3 MB |
| Daily Enrichment | KEY_4 `8532ac85` | 1x/day | ~100 | 3,000 | 0.6% | ~7 MB |
| On-demand | round-robin ALL | ad-hoc | ~10 | ~500 | 0.1% | ~1 MB |

**Per key max:** KEY_1 `c8d60e51` = 5.1k/mo (1%), KEY_2 `bdbd5149` = 6k/mo (1.2%), KEY_3 `29a07c93` = 1.2k/mo (0.24%), KEY_4 `8532ac85` = 3.1k/mo (0.6%)
**Wniosek:** Nawet najbardziej obciążony klucz (KEY_2) zużywa **1.2%** quota. Ogromny zapas. Flows mogą działać równolegle bez blokowania.

---

## 4. Komponenty do Zbudowania

### 4.1 Universal API Key Manager — `apikeyrotator` (PyPI)

> Gotowa biblioteka `pip install apikeyrotator` ([GitHub](https://github.com/PrimeevolutionZ/apikeyrotator)) — uniwersalny manager kluczy API z rotacją, retry logic, error classification. NIE jest specyficzny dla RapidAPI — działa z dowolnym API.

**Dlaczego ta biblioteka:**
- ✅ Sync (`APIKeyRotator`) + Async (`AsyncAPIKeyRotator`)
- ✅ Thread-safe `_ThreadSafeKeyManager`
- ✅ Auto error classification: RATE_LIMIT (429→rotate), TEMPORARY (5xx→retry), PERMANENT (401/403→remove key)
- ✅ Rotation strategies: round_robin, least-used, custom
- ✅ Middleware system (before/after request hooks)
- ✅ Built-in proxy rotation + User-Agent rotation
- ✅ Exponential backoff
- ✅ Per-key metrics (success rate, response time, rate limit count)
- ✅ `header_callback` — custom headers per provider (RapidAPI, Oxylabs, OpenAI...)

**Czego brakuje (dodamy jako middleware/wrapper):**
- ❌ Monthly quota tracking (from response headers)
- ❌ Hourly rate tracking per key
- ❌ State persistence across Docker restart

**Użycie dla RapidAPI — PRZETESTOWANE I DZIAŁAJĄCE (2026-02-13):**

> **⚠️ GOTCHA:** `apikeyrotator` auto-dodaje `Authorization: Key <klucz>` header na podstawie inferencji.
> RapidAPI NIE akceptuje tego headera (zwraca 401). Rozwiązanie: `StripAuthMiddleware`
> + `Authorization: "placeholder"` w header_callback żeby zablokować domyślną inferencję.

```python
from apikeyrotator import APIKeyRotator
from apikeyrotator.utils import ErrorClassifier, ErrorType
from apikeyrotator.middleware import RotatorMiddleware, RequestInfo, ResponseInfo


# WYMAGANE: Strip Authorization header — RapidAPI nie akceptuje go
class StripAuthMiddleware(RotatorMiddleware):
    """Removes auto-inferred Authorization header before sending request."""
    def before_request(self, request_info: RequestInfo) -> RequestInfo:
        if "Authorization" in request_info.headers:
            del request_info.headers["Authorization"]
        return request_info
    def after_request(self, response_info: ResponseInfo) -> ResponseInfo:
        return response_info


# WYMAGANE: Custom error classifier — 401 to header issue, nie zły klucz
class RapidAPIErrorClassifier(ErrorClassifier):
    def classify_error(self, response=None, exception=None):
        if response is not None and response.status_code == 401:
            return ErrorType.TEMPORARY  # nie usuwaj klucza z puli
        return super().classify_error(response=response, exception=exception)


# Quota tracking middleware (opcjonalne ale zalecane)
class QuotaTrackingMiddleware(RotatorMiddleware):
    """Reads X-RateLimit headers from RapidAPI responses."""
    def __init__(self):
        self.quota = {}
    def before_request(self, request_info: RequestInfo) -> RequestInfo:
        return request_info
    def after_request(self, response_info: ResponseInfo) -> ResponseInfo:
        h = response_info.headers
        self.quota = {
            "monthly_limit": h.get("X-RateLimit-Requests-Limit"),
            "monthly_remaining": h.get("X-RateLimit-Requests-Remaining"),
            "monthly_reset_sec": h.get("X-RateLimit-Requests-Reset"),
            "hourly_limit": h.get("x-ratelimit-internal-total-default-limit"),
            "hourly_remaining": h.get("x-ratelimit-internal-total-default-remaining"),
        }
        return response_info


def rapidapi_headers(key, existing_headers):
    return {
        "x-rapidapi-host": "amazon-data-scraper-api3.p.rapidapi.com",
        "x-rapidapi-key": key,
        "Content-Type": "application/json",
        "Authorization": "placeholder",  # BLOKUJE auto-inferencję, StripAuthMiddleware usunie przed wysłaniem
    }, {}


# FACTORY — tworzy rotator z listą kluczy
def create_rotator(keys: list[str]):
    quota = QuotaTrackingMiddleware()
    rotator = APIKeyRotator(
        api_keys=keys,
        header_callback=rapidapi_headers,
        error_classifier=RapidAPIErrorClassifier(),
        middlewares=[StripAuthMiddleware(), quota],
        max_retries=3,
        base_delay=1.0,
        timeout=60.0,
    )
    return rotator, quota


# Per-flow client factory — GŁÓWNY ENTRY POINT
def create_flow_client(flow_name: str, config: ScrapingConfig) -> "OxylabsRapidAPIClient":
    """Tworzy klienta z dedykowanymi kluczami dla danego flow.
    
    flow_name: "niche" | "monitoring" | "trends" | "enrichment" | "adhoc"
    Klucze pobierane z env var RAPIDAPI_KEYS_{FLOW_NAME} (np. RAPIDAPI_KEYS_NICHE=key1,key5)
    Pierwszy klucz = primary, reszta = fallback (rotator przełącza automatycznie na 429).
    """
    keys = config.get_keys_for_flow(flow_name)
    rotator, quota = create_rotator(keys)
    return OxylabsRapidAPIClient(rotator, config, quota)


# Użycie w flow:
# config = ScrapingConfig.from_env()
# client = create_flow_client("niche", config)
# response = client.search_products("funny cat t-shirt")
```

**Wyniki testów (2026-02-13):**

| Test | Status | Wynik |
|------|--------|-------|
| Multi-key rotation (3 req) | ✅ | Round-robin, 48 prod/req, 100% success |
| amazon_product (Kindle) | ✅ 200 | Title, price OK; BSR=[] (normal for Kindle) |
| amazon_bestsellers | ✅ 200 | Response OK (parsing varies by category slug) |
| amazon_pricing | ✅ 200 | Response OK (Kindle lacks offer data) |
| QuotaTrackingMiddleware | ✅ | Poprawnie parsuje X-RateLimit-* headers |
| Key statistics | ✅ | Per-key metrics: success rate, response time |
| **4-key round-robin** | ✅ | **Wszystkie 4 klucze użyte po kolei, każdy z osobnym quota** |
| **Per-flow isolation** | ✅ | **Flow "niche" użył TYLKO KEY_1+KEY_4, nie dotknął KEY_2/KEY_3** |
| **Per-key metrics** | ✅ | **total_requests, success_rate, avg_response_time per klucz** |
| **Quota tracking per key** | ✅ | **monthly_remaining i hourly_remaining parsowane z headers per klucz** |

**Quota stanu kluczy po testach (2026-02-13 03:02 UTC):**
```
KEY_1 ...c8d60e51: monthly_rem=499,991  hourly_rem=11,961
KEY_2 ...bdbd5149: monthly_rem=499,997  hourly_rem=11,906
KEY_3 ...29a07c93: monthly_rem=499,998  hourly_rem=11,901
KEY_4 ...8532ac85: monthly_rem=499,908  hourly_rem=11,927  ← używany wcześniej w dev
```

**Posiadane klucze (4 szt.):**

| Key | Suffix | Przypisanie | Stan |
|-----|--------|-------------|------|
| KEY_1 | `4a90dc...c8d60e51` | niche (primary) | ✅ aktywny |
| KEY_2 | `a103bf...bdbd5149` | monitoring (primary) | ✅ aktywny |
| KEY_3 | `37a881...29a07c93` | trends (primary) | ✅ aktywny |
| KEY_4 | `dc78fa...8532ac85` | enrichment (primary) | ✅ aktywny |

**Capacity z 4 kluczami:**

| Scenario | Keys | Hourly Capacity | Monthly Capacity |
|----------|------|-----------------|------------------|
| **Aktualny stan** | **4** | **4,000 req/hr** | **2M** |
| Light 24/7 | 2 | 2,000 req/hr | 1M |
| Medium 24/7 | 3-4 | 3-4k req/hr | 1.5-2M |
| Heavy | 5+ | 5k+ req/hr | 2.5M+ |

**Strategia przypisania kluczy: 1 klucz = 1 flow.**

Każdy flow dostaje **dedykowany klucz API** z osobnym limitem 1000/hr i 500k/mo.
Dzięki temu flows mogą działać **w pełni równolegle** bez wzajemnego blokowania.
Jeśli klucz flow'a trafi na limit (429) → `apikeyrotator` automatycznie przełącza na zapasowy klucz z puli.

| Flow | Primary (suffix) | Fallback | Quota (monthly_rem z testu) |
|------|-----------------|----------|----------------------------|
| `niche_validation_flow` | KEY_1 `...c8d60e51` | KEY_2 | 499,995 |
| `competitor_monitoring_flow` | KEY_2 `...bdbd5149` | KEY_3 | 499,997 |
| `trend_discovery_flow` | KEY_3 `...29a07c93` | KEY_1 | 499,998 |
| `daily_enrichment_flow` | KEY_4 `...8532ac85` | KEY_1 | 499,908 |
| on-demand / ad-hoc | round-robin ALL | — | — |

> **Fallback mapping cykliczny** (nie KEY_4 dla wszystkich): KEY_1→KEY_2→KEY_3→KEY_1.
> KEY_4 osobny (enrichment), fallback na KEY_1. Żaden klucz nie jest fallbackiem dla >2 flows.

> ✅ **Przetestowane 2026-02-13** — 4/4 testy PASS: round-robin, per-flow isolation, per-key metrics, quota tracking. 10 requestów, 100% success.

```python
# Konfiguracja w .env (prawdziwe klucze, fallback cykliczny):
# RAPIDAPI_KEYS_NICHE=4a90dc555amsh525b754db34d433p1ff4fdjsnbc41c8d60e51,a103bf929amshdbcba59430fcbd4p193111jsn7d48bdbd5149
# RAPIDAPI_KEYS_MONITORING=a103bf929amshdbcba59430fcbd4p193111jsn7d48bdbd5149,37a881405emshadc4ebcb5fa8bcep14703ajsnbf5029a07c93
# RAPIDAPI_KEYS_TRENDS=37a881405emshadc4ebcb5fa8bcep14703ajsnbf5029a07c93,4a90dc555amsh525b754db34d433p1ff4fdjsnbc41c8d60e51
# RAPIDAPI_KEYS_ENRICHMENT=dc78facff1mshcff474f283afde9p1434d9jsn250f8532ac85,4a90dc555amsh525b754db34d433p1ff4fdjsnbc41c8d60e51
# RAPIDAPI_KEYS_ADHOC=4a90dc555amsh525b754db34d433p1ff4fdjsnbc41c8d60e51,a103bf929amshdbcba59430fcbd4p193111jsn7d48bdbd5149,37a881405emshadc4ebcb5fa8bcep14703ajsnbf5029a07c93,dc78facff1mshcff474f283afde9p1434d9jsn250f8532ac85

# Factory per flow:
def create_flow_client(flow_name: str, config: ScrapingConfig) -> OxylabsRapidAPIClient:
    """Tworzy klienta z kluczami przypisanymi do danego flow."""
    keys = config.get_keys_for_flow(flow_name)
    rotator, quota = create_rotator(keys)
    return OxylabsRapidAPIClient(rotator, config, quota)
```

Przy budżecie ~12.9k req/miesiąc **1 klucz wystarczy**, ale 4 klucze dają pełną równoległość + redundancję.
Mamy 4 klucze = 4 flows równoległe. Jeśli potrzeba 5. flow → ad-hoc używa round-robin po wszystkich.

**Inne znalezione alternatywy (odrzucone):**

| Biblioteka | Dlaczego nie |
|-----------|-------------|
| `apirotater` (PyPI) | Prosty, brak async, brak middleware, singleton |
| `Curt-IA ApiKeyPool` | Copy-paste 1 plik, brak thread-safety, only 24h cooldown |
| `rubinexe/tenshi` | Random shuffle, zero state tracking, Gemini-only |
| `cenoff/GeminiConnect` | Gemini-specific proxy, nie generyczny |

### 4.2 `oxylabs_client.py` — RapidAPI Adapter

```python
# flows/scrapers/oxylabs_client.py
class OxylabsRapidAPIClient:
    """Thin wrapper over APIKeyRotator for Oxylabs-specific payloads.
    
    Wzorzec: psycopg2 + raw SQL (kompatybilny z istniejącym codebase).
    NIE używa ORM — zachowuje spójność z flows/tshirt_scraper/.
    """

    BASE_URL = "https://amazon-data-scraper-api3.p.rapidapi.com/queries"

    def __init__(self, rotator: APIKeyRotator, config: ScrapingConfig, quota: QuotaTrackingMiddleware = None):
        self.rotator = rotator
        self.config = config  # domain, geo, timeouts, rate limits z config.py
        self.quota = quota    # per-key quota tracking (auto-parsed from response headers)
        self._request_cache: dict[str, tuple[float, dict]] = {}  # TTL cache

    # Amazon Sources
    def search_products(self, query, domain=None, pages=1, start_page=1,
                        sort_by=None, category_id=None, context=None) -> SearchResult
    def get_product(self, asin, domain=None, geo=None) -> AmazonProduct
    def get_pricing(self, asin, domain=None) -> list[AmazonOffer]
    def get_bestsellers(self, node_id: str, domain=None, page=1) -> list[BestsellerItem]
        # UWAGA: node_id MUSI być numeric string (np. "7141123011"), NIE nazwa kategorii!

    # Competition (dedykowana metoda z logiką strona 4 + fallback)
    def get_competition_count(self, keyword, domain=None) -> CompetitionResult
        # 1. Pobierz start_page=4 (prawdziwy total_results)
        # 2. Jeśli pusta → fallback na stronę 1
        # 3. Oblicz relevance_ratio z organic results

    # Google Sources
    def get_trends(self, query) -> TrendData | None
        # ⚠️ Może zwrócić None jeśli API zwraca raw HTML zamiast parsed JSON
    def get_suggestions(self, query) -> list[str]

    # Internals
    def _post(self, payload, retries=3) -> dict
    def _check_quota(self) -> bool
    def _track_usage(self, source: str) -> None
    def _rate_limit(self) -> None  # token bucket, max 16 req/min
    def _cache_get(self, cache_key: str, ttl_seconds=3600) -> dict | None
    def _cache_set(self, cache_key: str, data: dict) -> None
```

### 4.2b Warstwa Persistence — rozszerzenie istniejącego `db.py`

> ⚠️ **NIE tworzymy nowego `oxylabs_repository.py`!** Istniejący `flows/tshirt_scraper/db.py`
> już ma `get_connection()`, `upsert_product()`, `save_keyword_competition()`.
> Rozszerzamy go o metody Oxylabs — jeden punkt zapisu do jednej tabeli.
>
> **Konwencja:** Codebase używa `psycopg2` + raw SQL. `sqlalchemy` jest w requirements.txt
> ale NIEUŻYWANE (legacy dep z marvin). Nowe metody MUSZĄ używać `psycopg2`.

```python
# flows/tshirt_scraper/db.py — ROZSZERZENIE (dodajemy metody, nie nowy plik)
# Istniejące metody: get_connection(), upsert_product(), save_keyword_competition(), ...
# Nowe metody:

def upsert_oxylabs_product(self, product: AmazonProduct) -> None:
    """Rozszerzenie istniejącego upsert_product o pola Oxylabs.
    INSERT ... ON CONFLICT (asin, marketplace) DO UPDATE — wzór z istniejącego codebase.
    Mapuje: sales_ranks → JSONB, primary_bsr → INTEGER, source → 'oxylabs_rapidapi'.
    """

def get_products_needing_enrichment(self, limit=50) -> list[str]:  # ASINy
    """SELECT WHERE primary_bsr IS NULL OR last_enriched < NOW() - '24h'"""

def get_tracked_asins(self) -> list[str]:
    """SELECT WHERE primary_bsr IS NOT NULL (produkty z BSR = śledzone)"""

def save_oxylabs_niche(self, analysis: NicheAnalysis) -> None:
    """UPDATE niche_scores z competition_count, competition_level, trends_data"""

def save_oxylabs_competition(self, result: CompetitionResult) -> None:
    """UPDATE keyword_competition z oxylabs_* kolumnami"""

def save_competitor_snapshot(self, snapshot: CompetitorSnapshot) -> None:
    """INSERT INTO bsr_daily_snapshots z rozszerzonymi kolumnami (price, rating, reviews)"""

def get_last_snapshot(self, asin: str, marketplace: str = "com") -> CompetitorSnapshot | None:
    """SELECT ostatni snapshot do porównania"""

def log_quota_usage(self, key_hash: str, source: str, status: int,
                    response_time_ms: int, monthly_remaining: int,
                    bandwidth_bytes: int = 0) -> None:
    """INSERT INTO oxylabs_quota_usage"""

def get_quota_state(self) -> QuotaStatus:
    """SELECT latest quota z DB (recovery po restarcie kontenera)"""
```

### 4.3 Pydantic Models

```python
# flows/scrapers/models.py
# WAŻNE: Dziedziczymy z istniejących modeli (flows/tshirt_scraper/models.py)
# żeby uniknąć duplikacji. Nowe pola = rozszerzenie, nie nowy model.

from flows.tshirt_scraper.models import Product, KeywordCompetition, BSRSnapshot, NicheScore


class SalesRank(BaseModel):
    """BSR z Amazon — produkt może mieć ranking w wielu kategoriach."""
    rank: int
    ladder: list[str]  # np. ["Clothing, Shoes & Jewelry", "Novelty T-Shirts"]
    category: str = ""  # ostatni element ladder = najwęższa kategoria

    @classmethod
    def from_oxylabs(cls, raw: dict) -> "SalesRank":
        ladder = raw.get("ladder", [])
        return cls(
            rank=raw.get("rank", 0),
            ladder=[item.get("name", "") if isinstance(item, dict) else str(item) for item in ladder],
            category=ladder[-1].get("name", "") if ladder and isinstance(ladder[-1], dict) else "",
        )

class AmazonProduct(Product):
    """Rozszerzenie istniejącego Product o pola Oxylabs.
    
    Dziedziczy: asin, marketplace, title, price, bsr_overall, rating,
    review_count, source, brand, image_url, product_url, keywords, ...
    Dodaje: sales_ranks (JSONB), primary_bsr, sales_volume, last_enriched.
    """
    sales_ranks: list[SalesRank] = []  # ARRAY — nie scalar! Produkt ma BSR w wielu kategoriach
    primary_bsr: int | None = None     # convenience: najniższy rank z sales_ranks
    primary_bsr_category: str | None = None
    sales_volume: str | None = None    # "1K+ bought in past month"
    last_enriched: str | None = None   # ISO timestamp ostatniego enrichmentu
    # marketplace dziedziczone z Product (default "com")
    # source dziedziczone z Product (default "openclaw", nadpisujemy na "oxylabs_rapidapi")

    @classmethod
    def from_oxylabs(cls, content: dict) -> "AmazonProduct":
        ranks = [SalesRank.from_oxylabs(r) for r in content.get("sales_rank", [])]
        primary = min(ranks, key=lambda r: r.rank) if ranks else None
        return cls(
            asin=content.get("asin", ""),
            marketplace="com",  # domain z requestu, domyślnie com
            title=content.get("title", ""),
            price=content.get("price"),
            rating=content.get("rating"),
            review_count=content.get("reviews_count"),
            bsr_overall=primary.rank if primary else None,
            bsr_category=primary.category if primary else None,
            sales_ranks=ranks,
            primary_bsr=primary.rank if primary else None,
            primary_bsr_category=primary.category if primary else None,
            brand=content.get("brand"),
            source="oxylabs_rapidapi",
            sales_volume=content.get("sales_volume"),
            # ... remaining fields
        )

class AmazonOffer(BaseModel):
    seller_name: str | None = None
    price: float | None = None
    condition: str | None = None  # "New", "Used"
    is_prime: bool = False
    is_buybox: bool = False
    shipping_cost: float | None = None

class BestsellerItem(BaseModel):
    rank: int
    asin: str | None = None
    title: str
    price: float | None = None
    rating: float | None = None
    url: str | None = None
    image_url: str | None = None
    category_node_id: str | None = None

class SearchResult(BaseModel):
    keyword: str
    marketplace: str = "com"
    total_results_count: int  # ⚠️ Dokładny tylko ze strony 3-4! Strona 1 zaniża ~50%
    page: int
    organic: list[AmazonProduct] = []
    paid: list[AmazonProduct] = []
    refinements: dict = {}
    last_visible_page: int | None = None

class CompetitionResult(BaseModel):
    keyword: str
    marketplace: str = "com"
    total_results: int       # Z STRONY 4 (prawdziwa wartość)
    search_page_used: int    # Która strona użyta (4 lub 1 fallback)
    organic_on_page: int
    relevant_matches: int
    relevance_ratio: float
    competition_level: str   # LOW / MEDIUM / HIGH / VERY_HIGH / SATURATED

class NicheAnalysis(BaseModel):
    keyword: str
    marketplace: str = "com"
    total_products: int
    avg_price: float
    avg_rating: float
    avg_reviews: int
    avg_bsr: int | None = None
    competition_level: str       # z CompetitionResult
    competition_count: int       # total_results ze strony 4
    relevance_ratio: float
    competition_score: int       # 0-100 (calculated)
    opportunity_score: int       # 0-100 (calculated)
    top_products: list[AmazonProduct] = []
    trends_data: dict = {}
    analyzed_at: str | None = None

class CompetitorSnapshot(BaseModel):
    asin: str
    marketplace: str = "com"
    price: float | None = None
    rating: float | None = None
    reviews_count: int | None = None
    bsr: int | None = None
    bsr_category: str | None = None
    tracked_at: str | None = None

class TrendData(BaseModel):
    keyword: str
    interest_over_time: list[dict] = []
    related_queries: list[dict] = []
    breakdown_by_region: list[dict] = []
    rising_queries: list[dict] = []
    is_parsed: bool = True  # False jeśli API zwróciło raw HTML

class QuotaStatus(BaseModel):
    monthly_limit: int = 500000
    monthly_remaining: int = 500000
    monthly_reset_sec: int = 0
    hourly_limit: int = 1000
    hourly_remaining: int = 1000
    keys_count: int = 1
    per_key_stats: dict = {}
    last_updated_from: str = "memory"  # "memory" | "db" | "api_response"
```

### 4.3 Prefect Flows

#### Flow 1: `niche_validation_flow`
```
Input: keyword (str)
Steps:
  1. amazon_search(keyword, start_page=4) → total_results_count (PRAWDZIWA liczba)
     ⚠️ Amazon zakłamuje total_results_count na stronie 1 (~50% zaniżone).
     Prawdziwa wartość pojawia się dopiero od strony 3-4.
     Fallback: jeśli strona 4 pusta → keyword ma <144 wyników → użyj strony 1.
  2. Filter relevant (t-shirt category)
  3. Get product details for top 10 ASINs
  4. Calculate competition_score + opportunity_score
  5. Get Google Trends data for keyword
  6. Save NicheAnalysis to DB
Output: NicheAnalysis with scores
```

#### Flow 2: `competitor_monitoring_flow`
```
Input: list of tracked ASINs
Steps:
  1. For each ASIN: get_product(asin)
  2. Compare with last saved data
  3. Detect changes: price ±10%, BSR ±20%, new reviews
  4. Save tracking snapshot
  5. Alert if significant changes
Output: list of ChangeAlert
```

#### Flow 3: `trend_discovery_flow`
```
Input: seed keywords list
Steps:
  1. For each keyword: google_trends(keyword)
  2. Extract rising related queries
  3. For top rising queries: amazon_search()
  4. Score each as potential niche
  5. Save discoveries to DB
Output: list of TrendDiscovery
```

#### Flow 4: `daily_enrichment_flow`
```
Input: none (reads from DB)
Steps:
  1. Get all products missing BSR from DB
  2. Batch get_product() for each ASIN
  3. Update DB with BSR, pricing, details
  4. Get bestseller updates for tracked categories
  5. Log quota usage
Output: enrichment stats
```

### 4.4 Database Schema (PostgreSQL — existing stack)

> ⚠️ **Integracja z istniejącym schematem:** Projekt już posiada tabele `amazon_products`,
> `keyword_competition`, `niche_scores`, `bsr_daily_snapshots` (w `tshirt_scraper/schema.sql`).
> 
> **Strategia:** Rozszerzamy istniejące tabele zamiast tworzyć równoległe.
> Nowe tabele mają prefix `oxylabs_` gdzie nie ma odpowiednika.

```sql
-- ═══════════════════════════════════════════════════
-- ROZSZERZENIE istniejącej amazon_products
-- Dodajemy kolumny których brakuje dla danych z Oxylabs
-- ═══════════════════════════════════════════════════
ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS sales_ranks JSONB;
    -- [{"rank": 751382, "ladder": [...], "category": "Novelty T-Shirts"}, ...]
ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS primary_bsr INTEGER;
ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS primary_bsr_category TEXT;
ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS sales_volume TEXT;
    -- "1K+ bought in past month"
ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS source TEXT DEFAULT 'openclaw';
    -- 'openclaw' | 'oxylabs_rapidapi' | 'apify'
ALTER TABLE amazon_products ADD COLUMN IF NOT EXISTS last_enriched TIMESTAMP;

-- ═══════════════════════════════════════════════════
-- ROZSZERZENIE istniejącej niche_scores
-- Dodajemy pola z competition analysis (strona 4 trick)
-- ═══════════════════════════════════════════════════
ALTER TABLE niche_scores ADD COLUMN IF NOT EXISTS competition_count INTEGER;
    -- total_results ze strony 4 (prawdziwa wartość)
ALTER TABLE niche_scores ADD COLUMN IF NOT EXISTS competition_level TEXT;
    -- LOW / MEDIUM / HIGH / VERY_HIGH / SATURATED
ALTER TABLE niche_scores ADD COLUMN IF NOT EXISTS relevance_ratio DECIMAL;
ALTER TABLE niche_scores ADD COLUMN IF NOT EXISTS search_page_used INTEGER DEFAULT 4;
ALTER TABLE niche_scores ADD COLUMN IF NOT EXISTS trends_data JSONB;

-- ═══════════════════════════════════════════════════
-- ROZSZERZENIE istniejącej keyword_competition
-- Dodajemy dane z competition-analysis spell
-- ═══════════════════════════════════════════════════
ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS oxylabs_total_results INTEGER;
ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS oxylabs_competition_level TEXT;
ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS oxylabs_relevance_ratio DECIMAL;
ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS oxylabs_search_page INTEGER;
ALTER TABLE keyword_competition ADD COLUMN IF NOT EXISTS oxylabs_analyzed_at TIMESTAMP;

-- ═══════════════════════════════════════════════════
-- ROZSZERZENIE istniejącej bsr_daily_snapshots
-- Competitor tracking = rozszerzony BSR snapshot
-- ═══════════════════════════════════════════════════
ALTER TABLE bsr_daily_snapshots ADD COLUMN IF NOT EXISTS price DECIMAL;
ALTER TABLE bsr_daily_snapshots ADD COLUMN IF NOT EXISTS rating DECIMAL;
ALTER TABLE bsr_daily_snapshots ADD COLUMN IF NOT EXISTS reviews_count INTEGER;
ALTER TABLE bsr_daily_snapshots ADD COLUMN IF NOT EXISTS bsr_category TEXT;
ALTER TABLE bsr_daily_snapshots ADD COLUMN IF NOT EXISTS source TEXT DEFAULT 'openclaw';

-- ═══════════════════════════════════════════════════
-- NOWA TABELA: API quota usage (nie ma odpowiednika)
-- ═══════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS oxylabs_quota_usage (
    id SERIAL PRIMARY KEY,
    api_key_hash TEXT NOT NULL,       -- SHA256 hash, NIE raw key!
    source TEXT NOT NULL,             -- amazon_search, amazon_product, etc.
    requests_count INTEGER DEFAULT 1,
    response_status INTEGER,          -- 200, 401, 429, 500, etc.
    response_time_ms INTEGER,
    monthly_remaining INTEGER,
    hourly_remaining INTEGER,
    bandwidth_bytes INTEGER,          -- rozmiar response (tracking 10GB limitu)
    recorded_at TIMESTAMP DEFAULT NOW()
);

-- Indeksy
CREATE INDEX IF NOT EXISTS idx_products_primary_bsr ON amazon_products(primary_bsr) WHERE primary_bsr IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_products_source ON amazon_products(source);
CREATE INDEX IF NOT EXISTS idx_products_last_enriched ON amazon_products(last_enriched);
CREATE INDEX IF NOT EXISTS idx_niche_competition_level ON niche_scores(competition_level);
CREATE INDEX IF NOT EXISTS idx_quota_recorded ON oxylabs_quota_usage(recorded_at);
CREATE INDEX IF NOT EXISTS idx_quota_key_hash ON oxylabs_quota_usage(api_key_hash);
```

### 4.5 Architektura Agentów — Scraping Domain

#### 4.5.1 `scraping-executor` — Router Tier 1

Lokalizacja: `H:\Github\orchestration\automagik-forge\.genie\agents\scraping-executor.md`

**Rola:** Odpowiednik `executor` ale wyspecjalizowany w scraping workflows. Klasyfikuje request i deleguje do specjalisty. NIE implementuje sam.

```
User
 ├── executor            (dev/code/Forge/OpenClaw — istniejący)
 └── scraping-executor   (scraping domain — NOWY)
       ├── oxylabs-ops     → API scraping, klucze, quota, flows
       ├── prefect-ops     → Docker stack, deploymenty, monitoring
       └── openclaw-ops    → fallback Pi scraping
```

**Routing scraping-executor:**
- Request o API/klucze/quota/parsowanie/flow scrapingowy → `oxylabs-ops`
- Request o Docker/deployment/schedule/Grafana → `prefect-ops`
- Request o Pi/fallback/browser → `openclaw-ops`
- Cross-domain (np. nowy flow end-to-end) → koordynuje sekwencyjnie: oxylabs-ops → prefect-ops → verify

#### 4.5.2 `oxylabs-ops` — Specialist Tier 2

Lokalizacja: `H:\Github\orchestration\automagik-forge\.genie\agents\oxylabs-ops.md`

**Relacja z innymi agentami (precyzyjne granice):**
- `scraping-executor` → koordynator, deleguje do mnie. Ja NIGDY nie deleguję (Tier 2).
- `prefect-ops` → Docker stack, Prefect UI, deploymenty, schedulery. **NIE** dotyka plików w `flows/scrapers/`.
- `oxylabs-ops` → buduje i debuguje pliki **WYŁĄCZNIE w `flows/scrapers/`** + rozszerzenia w `tshirt_scraper/db.py` i `tshirt_scraper/tasks/competition_analyzer.py`. Zarządza kluczami API i quota.
- `openclaw-ops` → fallback scraping na Pi. `scraping-executor` deleguje do niego gdy quota wyczerpana.

#### 4.5.3 Przepływy między agentami (Inter-Agent Protocols)

**Protocol 1: BUILD → DEPLOY → VERIFY (nowy flow)**
```
scraping-executor → oxylabs-ops: "Zbuduj flow X"
  oxylabs-ops: build + pytest → Done Report z Deployment Spec
scraping-executor → prefect-ops: "Deploy wg Deployment Spec"
  prefect-ops: deps + env + SQL + Docker rebuild + deployment + test run
scraping-executor → oxylabs-ops: "Verify output test run"
  oxylabs-ops: sprawdź dane w DB, response structure, quota impact
scraping-executor → user: "Flow X deployed ✅/❌"
```

**Protocol 2: ERROR → CLASSIFY → FIX → REDEPLOY**
```
prefect-ops wykrywa FAILED flow → raport do scraping-executor
scraping-executor klasyfikuje error:
  401/429/613/parsing/quota → oxylabs-ops
  OOM/network/DB → prefect-ops (sam naprawia)
Agent naprawia → Done Report → redeploy jeśli potrzeba → verify
```

**Tabela klasyfikacji błędów (scraping-executor + prefect-ops):**

| Error Pattern | Typ | Naprawia |
|---------------|-----|----------|
| 401 Unauthorized | API_AUTH | oxylabs-ops |
| 429 Too Many Requests | RATE_LIMIT | oxylabs-ops |
| 613, not supported | API_UNSUPPORTED | oxylabs-ops |
| KeyError/TypeError w parsowaniu | PARSING | oxylabs-ops |
| quota remaining: 0 | QUOTA_EXHAUSTED | oxylabs-ops + openclaw-ops |
| OOM, Killed, signal 9 | DOCKER_RESOURCE | prefect-ops |
| ConnectionError localhost | DOCKER_NETWORK | prefect-ops |
| psycopg2 error | DB_ERROR | prefect-ops |

**Protocol 3: QUOTA CRISIS**
```
scraping-executor → oxylabs-ops: optymalizuj (cache, dedup)
  jeśli nie wystarczy → scraping-executor → openclaw-ops: fallback Pi
  scraping-executor → prefect-ops: deploy FallbackClient, FORCE_FALLBACK=true
```

**Protocol 4: NOWY KLUCZ API**
```
oxylabs-ops: test klucza → assign do flow
scraping-executor → prefect-ops: "Dodaj env var, restart worker"
scraping-executor → oxylabs-ops: "Verify w produkcji"
```

**Deployment Spec (format przekazywany przez scraping-executor do prefect-ops):**
```json
{
  "files_created": ["flows/scrapers/niche_validation.py"],
  "files_modified": ["flows/tshirt_scraper/db.py"],
  "new_dependencies": ["apikeyrotator>=0.5"],
  "env_vars_required": {"RAPIDAPI_KEYS_NICHE": "key1,key2"},
  "schedule": "0 2 * * *",
  "migration_sql": "configs/oxylabs_migration.sql",
  "docker_rebuild": true,
  "pytest_result": "12/12 PASSED"
}
```

#### 4.5.4 Zmiany w `prefect-ops` (wymagane dla scraping domain)

`prefect-ops.md` i `prefect-ops-playbook.md` muszą zawierać:

1. **Wiedza o Oxylabs flows** — 4 flows, 4 klucze, env vars, schedule, limity
2. **Deployment Spec processing** — umiejętność przetwarzania spec od scraping-executor
3. **Klasyfikacja błędów** — tabela error patterns → kto naprawia
4. **Eskalacja do scraping-executor** — dla błędów API/parsing/quota (NIE naprawiaj sam)
5. **Oxylabs env vars** — `RAPIDAPI_KEYS_{FLOW}`, `SCRAPING_RATE_LIMIT_PER_MIN`
6. **Monitoring quota** — datasource PostgreSQL → `oxylabs_quota_usage`, dashboard Grafana
7. **Spell update** — `rapidapi-oxylabs-scraper` zamiast legacy `oxylabs-amazon-scraper`

**Status: ✅ DONE** — `prefect-ops.md` i `prefect-ops-playbook.md` zaktualizowane.

**Spelle agenta (ładowane na starcie sesji):**
1. `rapidapi-oxylabs-scraper.md` — pełna referenca API (13 sources, filtry, payloady, gotchas)
2. `competition-analysis.md` — keyword extraction, strona 4 trick, competition levels
3. `api-key-rotation-playbook.md` — tworzenie kont, per-flow klucze, monitoring quota ✅ CREATED

**Wiedza operacyjna agenta (z PRD do wbudowania w agenta):**

#### A. Architektura kluczy (Key-per-Flow)
```
4 klucze API → 4 flows równoległe
KEY_1 ...c8d60e51 → niche_validation_flow     (fallback: KEY_4)
KEY_2 ...bdbd5149 → competitor_monitoring_flow (fallback: KEY_4)
KEY_3 ...29a07c93 → trend_discovery_flow       (fallback: KEY_4)
KEY_4 ...8532ac85 → daily_enrichment_flow      (fallback: KEY_1)
Ad-hoc            → round-robin ALL keys

Env vars: RAPIDAPI_KEYS_{NICHE|MONITORING|TRENDS|ENRICHMENT|ADHOC}
Factory:  create_flow_client(flow_name, config) → OxylabsRapidAPIClient
Rotator:  apikeyrotator (PyPI) z StripAuthMiddleware + QuotaTrackingMiddleware
```

#### B. Known Gotchas (KRYTYCZNE — agent MUSI znać)
1. **StripAuthMiddleware** — `apikeyrotator` auto-dodaje `Authorization: Key <key>`. RapidAPI odrzuca (401). Rozwiązanie: middleware + `Authorization: "placeholder"` w header_callback.
2. **total_results_count kłamie na stronie 1** — Amazon deflate ~50%. Zawsze `start_page: 4`. Fallback na stronę 1 jeśli <144 wyników.
3. **sales_rank to ARRAY** — `[{"rank": 751382, "ladder": [{"name": "..."}, ...]}, ...]`. Produkt ma BSR w wielu kategoriach. Parser: `SalesRank.from_oxylabs()`.
4. **amazon_bestsellers: query = numeric node ID** — `"7141123011"` (Clothing), NIE `"fashion"`. Z `render: "html"`.
5. **amazon_sellers: status 613** — nie działa na free tier. Ignorować. Seller data z `amazon_pricing`.
6. **google_trends_explore: PARTIAL** — `parse: True` czasem zwraca raw HTML. Sprawdź `isinstance(content, str)`. Context params (date_from/to) zwracają 400.
7. **RATE_LIMITS["oxylabs"] w codebase = 5 req/s = BŁĘDNE** — prawdziwy limit to 1000/hr = ~16/min. Naprawić!
8. **DB: rozszerzaj istniejące tabele** — `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, NIE twórz nowych tabel kolidujących z `amazon_products`, `niche_scores`, `keyword_competition`, `bsr_daily_snapshots`.
9. **Persistence: psycopg2 + raw SQL** — NIE ORM. `ON CONFLICT (asin) DO UPDATE`. Spójność z `flows/tshirt_scraper/`.
10. **Quota po restarcie kontenera** — `QuotaTrackingMiddleware` in-memory. Przy starcie odczytaj z `oxylabs_quota_usage` DB.

#### C. Decision Trees (wbudowane w agenta)
```
KIEDY FALLBACK NA OPENCLAW?
├─ FORCE_FALLBACK=true → zawsze OpenClaw
├─ monthly_remaining < 10000 → OpenClaw
├─ hourly_remaining < 50 → OpenClaw  
├─ 3 consecutive errors → circuit breaker → OpenClaw
└─ else → Oxylabs RapidAPI

COMPETITION COUNT — KTÓRA STRONA?
├─ start_page=4 (domyślnie)
├─ strona 4 pusta? → keyword ma <144 wyników → fallback strona 1
└─ NIE ustawiaj category_id (szersza perspektywa)

BSR PARSING
├─ sales_rank to array? → tak → SalesRank.from_oxylabs() per element
├─ primary_bsr = min(rank) z array
└─ sales_rank puste? → BSR niedostępny (Kindle, digital)
```

#### D. Co agent buduje (Prefect flows)
```
Flow 1: niche_validation_flow
  keyword → competition count (strona 4) → search → enrich top 10 → trends → score → DB

Flow 2: competitor_monitoring_flow  
  tracked ASINs → get_product() → compare z last snapshot → alerts → DB

Flow 3: trend_discovery_flow
  seed keywords → google_trends → rising queries → Amazon validation → score → DB

Flow 4: daily_enrichment_flow
  products bez BSR → batch get_product() → bestsellers → quota log → DB
```

#### E. Co agent monitoruje
- **Quota per key** — monthly_remaining, hourly_remaining (z response headers)
- **Bandwidth** — ~250 MB/mo budżet, max 10 GB
- **Error rate** — >10% = problem, sprawdź klucz
- **Response time** — avg/p95 per source
- **Cache hit rate** — >30% = oszczędność quota

#### F. Scenariusze agenta
```
A. "Zbuduj nowy flow do scrapowania X"
   → Użyj rapidapi-oxylabs-scraper.md spell
   → create_flow_client(flow_name) pattern
   → Rate limiting w kliencie, nie w flow
   → Zapisz do istniejących tabel (ALTER TABLE jeśli brakuje kolumn)

B. "Flow X failuje z błędem Y"  
   → Sprawdź status code (401=auth/header, 429=rate limit, 613=unsupported, 5xx=retry)
   → Sprawdź quota (get_quota_status)
   → Sprawdź czy StripAuthMiddleware jest aktywny
   → Sprawdź payload (source, domain, parse)

C. "Quota się kończy"
   → Sprawdź per-key stats
   → Optymalizuj: cache TTL, dedup, mniej stron
   → Jeśli krytyczne → fallback na OpenClaw (deleguj do openclaw-ops)
   → Długoterminowo: dodaj nowe konto RapidAPI (playbook spell)

D. "Dodaj nowe źródło danych"
   → Sprawdź czy source istnieje w §2 tabeli
   → Przetestuj payload ręcznie
   → Dodaj metodę do OxylabsRapidAPIClient
   → Dodaj model do models.py
   → Dodaj kolumny do DB (ALTER TABLE)
   → Zaktualizuj rapidapi-oxylabs-scraper.md spell

E. "Zmień harmonogram flows"
   → Prefect deployment cron
   → Sprawdź że flows nie nakładają się na ten sam klucz (per-flow isolation)
   → Deleguj deployment do prefect-ops jeśli dotyczy Docker/Prefect config
```

### 4.6 Konfiguracja (.env)

```bash
# RapidAPI Oxylabs — klucze per flow (1 klucz = 1 flow, fallback cykliczny)
# KEY_1 ...c8d60e51 | KEY_2 ...bdbd5149 | KEY_3 ...29a07c93 | KEY_4 ...8532ac85
RAPIDAPI_KEYS_NICHE=4a90dc555amsh525b754db34d433p1ff4fdjsnbc41c8d60e51,a103bf929amshdbcba59430fcbd4p193111jsn7d48bdbd5149
RAPIDAPI_KEYS_MONITORING=a103bf929amshdbcba59430fcbd4p193111jsn7d48bdbd5149,37a881405emshadc4ebcb5fa8bcep14703ajsnbf5029a07c93
RAPIDAPI_KEYS_TRENDS=37a881405emshadc4ebcb5fa8bcep14703ajsnbf5029a07c93,4a90dc555amsh525b754db34d433p1ff4fdjsnbc41c8d60e51
RAPIDAPI_KEYS_ENRICHMENT=dc78facff1mshcff474f283afde9p1434d9jsn250f8532ac85,4a90dc555amsh525b754db34d433p1ff4fdjsnbc41c8d60e51
RAPIDAPI_KEYS_ADHOC=4a90dc555amsh525b754db34d433p1ff4fdjsnbc41c8d60e51,a103bf929amshdbcba59430fcbd4p193111jsn7d48bdbd5149,37a881405emshadc4ebcb5fa8bcep14703ajsnbf5029a07c93,dc78facff1mshcff474f283afde9p1434d9jsn250f8532ac85
RAPIDAPI_HOST=amazon-data-scraper-api3.p.rapidapi.com
RAPIDAPI_MONTHLY_QUOTA=500000         # per key
RAPIDAPI_HOURLY_RATE=1000             # per key
RAPIDAPI_BANDWIDTH_LIMIT_MB=10240     # per key

# Scraping defaults (wszystkie nadpisywalne per-request)
SCRAPING_DEFAULT_DOMAIN=com
SCRAPING_DEFAULT_GEO=          # puste = brak geo (t-shirty nie wymagają lokalizacji)
SCRAPING_MAX_PAGES_PER_SEARCH=3
SCRAPING_RATE_LIMIT_PER_MIN=16 # 1000/hr = ~16.6/min, per CLIENT (per flow, nie globalny)
SCRAPING_MAX_RETRIES=3
SCRAPING_TIMEOUT_SECONDS=60
SCRAPING_CACHE_TTL_SECONDS=3600  # 1h — nie odpytuj tego samego ASIN/keyword częściej

# Fallback
FORCE_FALLBACK=false           # true = zawsze OpenClaw, pomiń Oxylabs
FALLBACK_MONTHLY_THRESHOLD=10000   # przełącz na OpenClaw gdy monthly_remaining < X
FALLBACK_HOURLY_THRESHOLD=50       # przełącz gdy hourly_remaining < X
```

---

## 5. Integracja z Istniejącym Systemem

### 5.1 MCP Server (opcjonalnie)
RapidAPI oferuje natywną integrację MCP:
```json
{
  "mcpServers": {
    "RapidAPI Hub - Amazon Data Scraper API": {
      "command": "npx",
      "args": [
        "mcp-remote",
        "https://mcp.rapidapi.com",
        "--header", "x-api-host: amazon-data-scraper-api3.p.rapidapi.com",
        "--header", "x-api-key: <RAPIDAPI_KEY>"
      ]
    }
  }
}
```

### 5.2 Docker Compose
Dodanie env vars do `prefect-worker` service:
```yaml
environment:
  - RAPIDAPI_KEYS_NICHE=${RAPIDAPI_KEYS_NICHE}
  - RAPIDAPI_KEYS_MONITORING=${RAPIDAPI_KEYS_MONITORING}
  - RAPIDAPI_KEYS_TRENDS=${RAPIDAPI_KEYS_TRENDS}
  - RAPIDAPI_KEYS_ENRICHMENT=${RAPIDAPI_KEYS_ENRICHMENT}
  - RAPIDAPI_KEYS_ADHOC=${RAPIDAPI_KEYS_ADHOC}
  - RAPIDAPI_HOST=${RAPIDAPI_HOST:-amazon-data-scraper-api3.p.rapidapi.com}
  - SCRAPING_DEFAULT_DOMAIN=${SCRAPING_DEFAULT_DOMAIN:-com}
  - SCRAPING_RATE_LIMIT_PER_MIN=${SCRAPING_RATE_LIMIT_PER_MIN:-16}
  - SCRAPING_CACHE_TTL_SECONDS=${SCRAPING_CACHE_TTL_SECONDS:-3600}
  - FORCE_FALLBACK=${FORCE_FALLBACK:-false}
```

### 5.3 Trademark Blacklist Integration
Wyniki z Oxylabs filtrowane przez istniejący 193-brand blacklist przed zapisem.

### 5.4 Scoring Algorithm Integration
Competition/Opportunity scores kompatybilne z istniejącym System A/B scoring (62 vs 69/100).

---

## 6. Metryki Sukcesu

| Metryka | Cel | Jak mierzyć |
|---------|-----|-------------|
| Products/minute (search) | >100 | Oxylabs: 48/req, 16 req/min = 768/min (listings only, BSR wymaga osobnych req per ASIN) |
| Quota utilization | <5% | oxylabs_quota_usage table |
| Bandwidth utilization | <5% | oxylabs_quota_usage.bandwidth_bytes sum/month |
| Niche discovery | 5+ nisz/tydzień | niche_scores count WHERE competition_level IS NOT NULL |
| BSR coverage | >80% products | amazon_products WHERE primary_bsr IS NOT NULL / total |
| Fallback rate | <5% | oxylabs_quota_usage WHERE source = 'openclaw_fallback' |
| Data freshness | <24h | last_enriched timestamps |
| Cache hit rate | >30% | Zmniejsza zużycie quota przez deduplication |

---

## 7. Ryzyka i Mitygacja

| Ryzyko | Impact | Prawdopodobieństwo | Mitygacja |
|--------|--------|-------------------|-----------|
| RapidAPI usunie free tier | High | Low | Fallback na OpenClaw + ewentualnie Oxylabs direct |
| Quota 500k za mało | Low | Very Low | Budżet ~12.9k/mo = 2.6% użycia |
| Rate limit 1000/hr | Medium | Medium | Rate limiter + queue + rozproszone w czasie. ⚠️ Poprawić istniejący `RATE_LIMITS["oxylabs"]` (błędnie ustawiony na 5 req/s = 300/min!) |
| API key leak | High | Low | .env file, nie w kodzie, gitignore. W DB przechowywać SHA256 hash, nie raw key |
| Amazon blokuje Oxylabs | Low | Very Low | To problem Oxylabs, nie nasz |
| reviews/questions niedostępne | Low | N/A | OpenClaw scraping jako fallback |
| **`total_results_count` zakłamany na stronie 1** | **Medium** | **High (~50%)** | **Zawsze `start_page: 4` dla competition count. Fallback na stronę 1 jeśli pusta (<144 wyników).** |
| **Bandwidth limit 10GB/mo** | **Low** | **Very Low** | **~250 MB/mo szacowane = 2.5%. Ale `parse: False` (raw HTML) = ~1.3MB/req — unikać nieparsowanych requestów.** |
| **Utrata stanu quota po restarcie kontenera** | **Medium** | **Medium** | **`QuotaTrackingMiddleware` in-memory. Przy starcie: odczyt z `oxylabs_quota_usage` DB + pierwszy response header.** |
| **Concurrent flows zjadają quota** | **Low** | **Low** | **Każdy flow ma dedykowany klucz z osobnym limitem. Rotator przełącza na zapasowy klucz jeśli primary trafi na 429.** |
| **Status 613 (amazon_sellers)** | **Low** | **N/A** | **Ignorować. Seller data częściowo dostępna z `amazon_pricing`. Nie blokuje workflow.** |

---

## 8. Plan Implementacji — Taski i Podtaski

> Każdy task ma unikalne ID. Podtaski oznaczone literami (a, b, c...).
> Zależności między taskami wskazane w nawiasach `[wymaga: ...]`.
> 
> **7 Faz:**
> - Faza 1: Core Infrastructure (T1.x) — klient API, modele, DB, testy
> - Faza 2: Prefect Flows (T2.x) — 4 scraping flows
> - Faza 3: Agent & Documentation (T3.x) — agenci, spelle, protokoły, logi
> - Faza 4: Monitoring & Optimization (T4.x) — Grafana, alerty, fallback
> - Faza 5: Testowanie Agentów (T5.x) — behawioralne testy + 3 checkpointy analityczne
> - Faza 6: Dostosowanie do Forge (T6.x) — wish system, task lifecycle, worktrees, monitoring
> - **Faza 7: Production-Ready Intelligent Scraper 24/7 (T7.x)** — unified pipeline, Marvin AI, OpenClaw, dedup, deep analysis, self-healing
>
> **Konwencje:**
> - DB: rozszerzamy istniejące tabele (`amazon_products`, `niche_scores`, `keyword_competition`, `bsr_daily_snapshots`) + 1 nowa (`oxylabs_quota_usage`)
> - Persistence: `psycopg2` + raw SQL z `ON CONFLICT` upsert (wzorzec z istniejącego codebase)
> - Config: wszystko z env vars, nie hardcode
> - BSR: `sales_rank` to array obiektów `{rank, ladder}` — parser wyciąga `primary_bsr`

---

### Faza 1: Core Infrastructure

#### T1.1 — `flows/scrapers/oxylabs_client.py` — RapidAPI Adapter
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\flows\scrapers\oxylabs_client.py`

- [ ] **T1.1a** Utworzyć katalog `flows/scrapers/` z `__init__.py`
- [ ] **T1.1b** Zaimplementować `StripAuthMiddleware` — usuwanie `Authorization` header (przetestowany pattern z §4.1)
- [ ] **T1.1c** Zaimplementować `RapidAPIErrorClassifier` — 401→TEMPORARY (nie usuwaj klucza)
- [ ] **T1.1d** Zaimplementować `QuotaTrackingMiddleware` — parsowanie `X-RateLimit-*` headers z odpowiedzi + zapis do `self.quota` dict. **Przy starcie**: odczyt ostatniego stanu z DB (`oxylabs_quota_usage`) żeby przeżyć restart kontenera.
- [ ] **T1.1e** Zaimplementować `rapidapi_headers()` callback — `x-rapidapi-host`, `x-rapidapi-key`, `Authorization: "placeholder"`
- [ ] **T1.1f** Zaimplementować `create_rotator(keys)` factory — łączy middleware + classifier + callback
- [ ] **T1.1f2** Zaimplementować `create_flow_client(flow_name, config)` — tworzy klienta z kluczami przypisanymi do danego flow (`config.get_keys_for_flow(flow_name)`)
- [ ] **T1.1g** Zaimplementować klasę `OxylabsRapidAPIClient(rotator, config, quota_middleware)`:
  - `search_products(query, domain, pages, start_page, sort_by, category_id, context)` — amazon_search
  - `get_product(asin, domain, geo)` — amazon_product (BSR, details). `geo` domyślnie puste (z config).
  - `get_pricing(asin, domain)` — amazon_pricing (offers, sellers)
  - `get_bestsellers(node_id: str, domain, page)` — amazon_bestsellers. **UWAGA: `node_id` MUSI być numeric string (np. `"7141123011"`), NIE nazwa kategorii!** Dodać `render: "html"` w payload.
  - `get_competition_count(keyword, domain)` — **dedykowana metoda**: start_page=4, bez category_id, fallback na stronę 1 jeśli pusta. Zwraca `CompetitionResult`.
  - `get_trends(query)` → `TrendData | None` — **⚠️ Może zwrócić None jeśli API zwraca raw HTML zamiast parsed JSON**
  - `get_suggestions(query)` — google_suggest
  - `search_google(query, domain, pages)` — google_search
- [ ] **T1.1h** Zaimplementować `_post(payload)` — wspólna metoda POST z obsługą błędów, retry, logging, **tracking bandwidth** (`len(response.content)`)
- [ ] **T1.1i** Zaimplementować `get_quota_status()` — zwraca `QuotaStatus` z `QuotaTrackingMiddleware` (in-memory) + fallback na DB
- [ ] **T1.1j** Dodać rate limiting — token bucket w kliencie, max `SCRAPING_RATE_LIMIT_PER_MIN` req/min (domyślnie 16 per key). **To jedyna warstwa throttlingu** — flows NIE dodają własnych `time.sleep()`. `apikeyrotator` obsługuje retry/backoff na 429, klient obsługuje budżet per-minutę. **⚠️ Poprawić istniejący `RATE_LIMITS["oxylabs"]` w codebase (błędnie ustawiony na 5 req/s = 300/min!)**
- [ ] **T1.1k** Dodać logging — każdy request: source, query, status_code, response_time, quota_remaining, bandwidth_bytes
- [ ] **T1.1l** Dodać in-memory cache (TTL z config) — `_cache_get(key, ttl)` / `_cache_set(key, data)`. Deduplication per-client. **⚠️ Cache jest per-instancja klienta (per flow), nie shared.** Cross-flow dedup realizowany przez DB check (`last_enriched < 1h` w T1.5b).

#### T1.2 — `flows/scrapers/models.py` — Pydantic Models (rozszerzenia istniejących)
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\flows\scrapers\models.py`

> **WAŻNE:** `AmazonProduct` DZIEDZICZY z istniejącego `Product` (flows/tshirt_scraper/models.py).
> Nie duplikujemy pól — dodajemy tylko nowe (sales_ranks, primary_bsr, sales_volume, last_enriched).
> Wszystkie modele mają pole `marketplace: str = "com"` (spójność z istniejącymi tabelami).

- [ ] **T1.2a** Model `SalesRank` — rank (int), ladder (list[str]), category (str). Parser `from_oxylabs(raw_dict)` wyciąga rank + ladder z `{"rank": 751382, "ladder": [{"name": "Clothing"}, ...]}`.
- [ ] **T1.2b** Model `AmazonProduct(Product)` — **dziedziczy z `tshirt_scraper.models.Product`**. Dodaje: `sales_ranks: list[SalesRank]`, `primary_bsr: int | None`, `primary_bsr_category: str | None`, `sales_volume: str | None`, `last_enriched: str | None`. Parser `from_oxylabs(content)` mapuje też pola rodzica (`bsr_overall ← primary_bsr`, `review_count ← reviews_count`, `source ← "oxylabs_rapidapi"`).
- [ ] **T1.2c** Model `AmazonOffer` — seller_name, price, condition, is_prime, is_buybox, shipping_cost, `marketplace: str = "com"`
- [ ] **T1.2d** Model `BestsellerItem` — rank, asin, title, price, rating, url, image_url, category_node_id, `marketplace: str = "com"`
- [ ] **T1.2e** Model `SearchResult` — keyword, `marketplace`, total_results_count (⚠️ dokładny tylko ze strony 3-4!), page, organic: list[AmazonProduct], paid: list[AmazonProduct], refinements: dict, last_visible_page
- [ ] **T1.2f** Model `CompetitionResult` — keyword, `marketplace`, total_results (ze strony 4!), search_page_used (4 lub 1), organic_on_page, relevant_matches, relevance_ratio, competition_level (LOW→SATURATED)
- [ ] **T1.2g** Model `NicheAnalysis` — keyword, `marketplace`, total_products, avg_price, avg_rating, avg_reviews, avg_bsr, competition_level, competition_count, relevance_ratio, competition_score (0-100), opportunity_score (0-100), top_products, trends_data, analyzed_at
- [ ] **T1.2h** Model `CompetitorSnapshot` — asin, `marketplace`, price, rating, reviews_count, bsr, bsr_category, tracked_at
- [ ] **T1.2i** Model `TrendData` — keyword, interest_over_time, related_queries, breakdown_by_region, rising_queries, `is_parsed: bool` (False jeśli API zwróciło raw HTML)
- [ ] **T1.2j** Model `QuotaStatus` — monthly_limit, monthly_remaining, monthly_reset_sec, hourly_limit, hourly_remaining, keys_count, per_key_stats, `last_updated_from: str` ("memory" | "db" | "api_response")
- [ ] **T1.2k** Dodać parsery `from_oxylabs_response()` na modelach wymagających konwersji (AmazonProduct, SalesRank, SearchResult, CompetitionResult)

#### T1.3 — Konfiguracja Środowiska
- [ ] **T1.3a** Dodać do `.env` 4 prawdziwe klucze per flow (patrz §4.1 — tabela "Posiadane klucze"): `RAPIDAPI_KEYS_NICHE=KEY_1,KEY_4`, `RAPIDAPI_KEYS_MONITORING=KEY_2,KEY_4`, `RAPIDAPI_KEYS_TRENDS=KEY_3,KEY_4`, `RAPIDAPI_KEYS_ENRICHMENT=KEY_4,KEY_1`, `RAPIDAPI_KEYS_ADHOC=ALL`. Plus: `RAPIDAPI_HOST`, `RAPIDAPI_MONTHLY_QUOTA=500000`, `RAPIDAPI_HOURLY_RATE=1000`, `RAPIDAPI_BANDWIDTH_LIMIT_MB=10240`
- [ ] **T1.3b** Dodać do `.env`: `SCRAPING_RATE_LIMIT_PER_MIN=16`, `SCRAPING_MAX_RETRIES=3`, `SCRAPING_TIMEOUT_SECONDS=60`, `SCRAPING_CACHE_TTL_SECONDS=3600`, `SCRAPING_DEFAULT_GEO=` (puste)
- [ ] **T1.3c** Dodać do `.env`: `FORCE_FALLBACK=false`, `FALLBACK_MONTHLY_THRESHOLD=10000`, `FALLBACK_HOURLY_THRESHOLD=50`
- [ ] **T1.3d** Dodać do `docker-compose.yml` w service `prefect-worker`: wszystkie env vars z T1.3a-c
- [ ] **T1.3e** Dodać do `worker/requirements.txt`: `apikeyrotator>=0.5`, `pydantic>=2.0` (explicit — teraz implicit dep od marvin/prefect)
- [ ] **T1.3f** Utworzyć `flows/scrapers/config.py` — dataclass `ScrapingConfig` z `get_keys_for_flow(flow_name)` — mapowanie flow→klucze z env vars. Singleton pattern.
- [ ] **T1.3g** **⚠️ Poprawić istniejący `RATE_LIMITS["oxylabs"]`** w codebase (aktualnie `req_per_sec: 5` = 300/min — błędne! Powinno być `req_per_min: 16`)

#### T1.4 — Migracja Bazy Danych [wymaga: analiza istniejącego schema.sql]
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\configs\` (dopisać do `init.sql` lub osobna migracja)

> **⚠️ UWAGA:** Tabele `amazon_products`, `keyword_competition`, `niche_scores`, `bsr_daily_snapshots`
> istnieją w `tshirt_scraper/schema.sql`, ale **NIE są tworzone w `init.sql`** (który ma tylko
> `system_logs` i `audit_log`). Przed ALTER TABLE trzeba najpierw upewnić się że tabele istnieją!
>
> **Strategia:** CREATE TABLE IF NOT EXISTS (z schema.sql) → ALTER TABLE ADD COLUMN IF NOT EXISTS.
> Jedyna NOWA tabela to `oxylabs_quota_usage`.

- [ ] **T1.4a** **NAJPIERW:** Zweryfikować czy tabele bazowe (`amazon_products`, `keyword_competition`, `niche_scores`, `bsr_daily_snapshots`) istnieją w produkcyjnej DB. Jeśli NIE → skopiować CREATE TABLE z `schema.sql` do migracji. Użyć `CREATE TABLE IF NOT EXISTS`.
- [ ] **T1.4b** `ALTER TABLE amazon_products` — dodać kolumny: `sales_ranks JSONB`, `primary_bsr INTEGER`, `primary_bsr_category TEXT`, `sales_volume TEXT`, `source TEXT DEFAULT 'openclaw'`, `last_enriched TIMESTAMP`
- [ ] **T1.4c** `ALTER TABLE niche_scores` — dodać kolumny: `competition_count INTEGER`, `competition_level TEXT`, `relevance_ratio DECIMAL`, `search_page_used INTEGER DEFAULT 4`, `trends_data JSONB`
- [ ] **T1.4d** `ALTER TABLE keyword_competition` — dodać kolumny: `oxylabs_total_results INTEGER`, `oxylabs_competition_level TEXT`, `oxylabs_relevance_ratio DECIMAL`, `oxylabs_search_page INTEGER`, `oxylabs_analyzed_at TIMESTAMP`
- [ ] **T1.4e** `ALTER TABLE bsr_daily_snapshots` — dodać kolumny: `price DECIMAL`, `rating DECIMAL`, `reviews_count INTEGER`, `bsr_category TEXT`, `source TEXT DEFAULT 'openclaw'`
- [ ] **T1.4f** `CREATE TABLE oxylabs_quota_usage` — api_key_hash (SHA256!), source, requests_count, response_status, response_time_ms, monthly_remaining, hourly_remaining, bandwidth_bytes, recorded_at
- [ ] **T1.4g** Indeksy: `idx_products_primary_bsr`, `idx_products_source`, `idx_products_last_enriched`, `idx_niche_competition_level`, `idx_quota_recorded`, `idx_quota_key_hash`
- [ ] **T1.4h** Sprawdzić kompatybilność z istniejącym `schema.sql` — kolumny nie mogą kolidować z istniejącymi. Użyć `IF NOT EXISTS` wszędzie.
- [ ] **T1.4i** Migracja idempotentna — wielokrotne uruchomienie nie powoduje błędów
- [ ] **T1.4j** Dodać migrację do `init.sql` lub osobny plik `configs/oxylabs_migration.sql` ładowany po `init.sql`

#### T1.5 — Rozszerzenie `flows/tshirt_scraper/db.py` — Metody Oxylabs [wymaga: T1.2, T1.4]
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\flows\tshirt_scraper\db.py` (istniejący plik!)

> **NIE tworzymy nowego `oxylabs_repository.py`!** Rozszerzamy istniejący `db.py`
> który już ma `get_connection()`, `upsert_product()`, `save_keyword_competition()`.
> Wzorzec: `psycopg2` + raw SQL z `ON CONFLICT` upsert (jak reszta codebase).

- [ ] **T1.5a** `upsert_oxylabs_product(product: AmazonProduct)` — rozszerzenie istniejącego `upsert_product()` o pola Oxylabs. INSERT INTO amazon_products ON CONFLICT (asin, marketplace) DO UPDATE. Mapowanie `sales_ranks` → JSONB, `primary_bsr` → INTEGER, `source` → 'oxylabs_rapidapi'.
- [ ] **T1.5b** `get_products_needing_enrichment(limit)` — SELECT WHERE primary_bsr IS NULL OR last_enriched < NOW() - '24h'. **Cross-flow dedup** — nie odpytuj ASIN jeśli enriched <1h temu.
- [ ] **T1.5c** `get_tracked_asins()` — SELECT WHERE primary_bsr IS NOT NULL (produkty z BSR = śledzone)
- [ ] **T1.5d** `save_oxylabs_niche(analysis: NicheAnalysis)` — INSERT/UPDATE niche_scores z nowymi kolumnami (competition_count, competition_level, trends_data)
- [ ] **T1.5e** `save_oxylabs_competition(result: CompetitionResult)` — UPDATE keyword_competition z oxylabs_* kolumnami
- [ ] **T1.5f** `save_competitor_snapshot(snapshot: CompetitorSnapshot)` — INSERT INTO bsr_daily_snapshots z rozszerzonymi kolumnami (price, rating, reviews)
- [ ] **T1.5g** `get_last_snapshot(asin, marketplace)` — SELECT ostatni snapshot do porównania
- [ ] **T1.5h** `log_quota_usage(key_hash, source, status, time_ms, remaining, bandwidth_bytes)` — INSERT INTO oxylabs_quota_usage
- [ ] **T1.5i** `get_quota_state()` — SELECT latest quota z DB (recovery po restarcie kontenera)

#### T1.6 — Testy Jednostkowe
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\tests\scrapers\`

- [ ] **T1.6a** Test `StripAuthMiddleware` — sprawdź że `Authorization` jest usunięty przed requestem
- [ ] **T1.6b** Test `RapidAPIErrorClassifier` — 401→TEMPORARY, 429→RATE_LIMIT, 500→TEMPORARY, 200→None
- [ ] **T1.6c** Test `QuotaTrackingMiddleware` — parsowanie X-RateLimit headers, poprawne wartości w `quota` dict
- [ ] **T1.6d** Test `OxylabsRapidAPIClient` metody — mock `rotator.post()`, sprawdź payloady:
  - `search_products` → poprawny JSON z `source: amazon_search`, `start_page`, `parse: True`
  - `get_product` → `source: amazon_product`, `query: ASIN`, brak `geo` jeśli puste w config
  - `get_bestsellers` → `query` = numeric node ID (nie nazwa kategorii!), `render: "html"`
  - `get_competition_count` → 2 requesty (strona 4 + fallback), zwraca `CompetitionResult`
- [ ] **T1.6e** Test `SalesRank.from_oxylabs()` — parsowanie `{"rank": 751382, "ladder": [{"name": "..."}]}` → SalesRank
- [ ] **T1.6f** Test `AmazonProduct.from_oxylabs()` — pełny parser, poprawny `primary_bsr` (najniższy rank z array)
- [ ] **T1.6g** Test rozszerzenia `db.py` — mock psycopg2, sprawdź SQL queries (`upsert_oxylabs_product` z JSONB sales_ranks, ON CONFLICT (asin, marketplace), `save_oxylabs_niche`, `log_quota_usage`)
- [ ] **T1.6h** Test rate limiting — sprawdź że nie przekracza `SCRAPING_RATE_LIMIT_PER_MIN` (jedyna warstwa throttlingu)
- [ ] **T1.6i** Test in-memory cache — set/get/TTL expiry/deduplication
- [ ] **T1.6j** Test integracyjny (opcjonalny, wymaga klucza) — jeden request do RapidAPI, sprawdź response structure
- [ ] **T1.6k** Fixtures — przykładowe odpowiedzi API jako JSON: `tests/fixtures/amazon_search_response.json`, `amazon_product_response.json`, `amazon_pricing_response.json`
- [ ] **T1.6l** Test 429 rotation — mock response 429 na KEY_1 → sprawdź że rotator przełącza na KEY_2 (fallback) i NIE usuwa KEY_1 permanentnie (ErrorType.RATE_LIMIT, nie PERMANENT)
- [ ] **T1.6m** Test `AmazonProduct(Product)` dziedziczenie — sprawdź że pola rodzica (asin, marketplace, bsr_overall) są poprawnie mapowane z `from_oxylabs()`

---

### Faza 2: Prefect Flows

#### T2.1 — `niche_validation_flow.py` [wymaga: T1.1, T1.2, T1.4, T1.5]
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\flows\scrapers\niche_validation_flow.py`

- [ ] **T2.1a** Task `extract_keyword(title, brand)` — czyszczenie noise words z tytułu (statyczna lista regex z competition-analysis.md spell, NIE LLM)
- [ ] **T2.1b** Task `get_real_competition_count(keyword, client)` — **rozszerzenie istniejącego `tasks/competition_analyzer.py`** (dodać parametr `source="oxylabs"|"openclaw"`). Dla source="oxylabs": wywołuje `client.get_competition_count(keyword)` (strona 4 + fallback). Dla source="openclaw": istniejąca logika z `OpenClawClient`. Zwraca `CompetitionResult`.
- [ ] **T2.1c** Task `search_niche(keyword, client)` — `client.search_products(keyword, start_page=1)` → organic results, paid count, refinements
- [ ] **T2.1d** Task `enrich_top_products(asins, client)` — `client.get_product(asin)` dla top 10 ASINów → BSR (`primary_bsr` z `SalesRank` parser), price, reviews
- [ ] **T2.1e** Task `get_trends_data(keyword, client)` — `client.get_trends(keyword)`. **⚠️ Obsłużyć None** (raw HTML fallback) — jeśli None, kontynuuj bez trends.
- [ ] **T2.1f** Task `calculate_scores(search_data, product_data, trends_data, competition)`:
  - `competition_score` — bazowany na `competition.total_results` (strona 4!) + `competition.relevance_ratio`
  - `opportunity_score` — niska konkurencja + trend rosnący + dobra cena + niski avg_reviews
- [ ] **T2.1g** Flow `niche_validation_flow(keyword)` — orkiestrator T2.1a-f → `OxylabsRepository.save_niche_analysis()` + `upsert_product()` dla top produktów
- [ ] **T2.1h** Obsługa błędów — retry na 429/5xx, skip na 4xx, log quota po każdym requeście. **Sprawdź quota przed startem** — jeśli za mało, skip lub fallback.
- [ ] **T2.1i** Rate limiting — obsługiwane przez klienta (T1.1j token bucket). Flow NIE dodaje własnych `time.sleep()` — jedna warstwa throttlingu.

#### T2.2 — `competitor_monitoring_flow.py` [wymaga: T1.1, T1.2, T1.4, T1.5]
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\flows\scrapers\competitor_monitoring_flow.py`

- [ ] **T2.2a** Task `get_tracked_asins(repo)` — `OxylabsRepository.get_tracked_asins()` z limitem `max_asins_per_run` (domyślnie 50)
- [ ] **T2.2b** Task `fetch_current_data(asin, client)` — `client.get_product(asin)` → `AmazonProduct`. ⚠️ Sprawdź cache — jeśli ten ASIN był odpytany <1h temu, pomiń (deduplication z T1.1l)
- [ ] **T2.2c** Task `compare_with_previous(asin, current, repo)` — `repo.get_last_snapshot(asin)` → porównanie:
  - Zmiana ceny ±10%
  - Zmiana BSR ±20%
  - Nowe recenzje (>5 nowych)
  - Zmiana availability
- [ ] **T2.2d** Task `save_snapshot(snapshot, repo)` — `repo.save_competitor_snapshot()` + `repo.upsert_product()` (aktualizacja amazon_products)
- [ ] **T2.2e** Task `generate_alerts(changes)` — lista zmian znaczących, log do audit_log
- [ ] **T2.2f** Flow `competitor_monitoring_flow()` — batch processing, 2s delay. **⚠️ 2 req/ASIN** (product + ewentualnie pricing) → `max_asins_per_run * 2` = max quota per run
- [ ] **T2.2g** Parametr `max_asins_per_run` — domyślnie 50 (= 100 requestów max). Sprawdź hourly quota przed startem.

#### T2.3 — `trend_discovery_flow.py` [wymaga: T1.1, T1.2, T1.4, T1.5]
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\flows\scrapers\trend_discovery_flow.py`

- [ ] **T2.3a** Task `get_seed_keywords()` — lista bazowych keywords z konfiguracji lub DB. Np. top 20 kategorii t-shirtów.
- [ ] **T2.3b** Task `fetch_trends(keyword, client)` — `client.get_trends(keyword)`. **⚠️ Obsłuż `None` return** (raw HTML) — loguj warning, pomiń keyword.
- [ ] **T2.3c** Task `extract_rising_queries(trends_data: TrendData)` — filtruj `rising_queries` ze statusem "RISING" lub wzrostem >100%. Sprawdź `is_parsed` flag.
- [ ] **T2.3d** Task `validate_rising_on_amazon(query, client)` — `client.get_competition_count(query)` → competition level. Używa cache (ten sam keyword mógł być sprawdzony przez niche_validation).
- [ ] **T2.3e** Task `score_trend(trend_data, competition)` — rising trend + niska konkurencja = OPPORTUNITY
- [ ] **T2.3f** Flow `trend_discovery_flow()` — orkiestrator: seed → trends → rising → Amazon → scoring → `repo.save_niche_analysis()`
- [ ] **T2.3g** **Fallback:** jeśli `google_trends_explore` zwraca same raw HTML → loguj error, flow kończy się gracefully (nie crash). Trends to "nice to have", nie bloker.

#### T2.4 — `daily_enrichment_flow.py` [wymaga: T1.1, T1.2, T1.4, T1.5]
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\flows\scrapers\daily_enrichment_flow.py`

- [ ] **T2.4a** Task `get_products_needing_enrichment(repo)` — `repo.get_products_needing_enrichment(limit=max_requests_per_run)`
- [ ] **T2.4b** Task `enrich_product(asin, client)` — `client.get_product(asin)` → `AmazonProduct` z pełnymi danymi (BSR, sales_ranks, price)
- [ ] **T2.4c** Task `batch_enrich(asins, client, repo)` — przetwarzaj z rate limiting. **Sprawdź cache** — pomiń jeśli ASIN odpytany <1h temu. `repo.upsert_product()` po każdym.
- [ ] **T2.4d** Task `scan_bestsellers(node_ids, client)` — `client.get_bestsellers(node_id)` dla kluczowych kategorii. **Node IDs (nie nazwy!):** `7141123011`=Clothing, `9056921011`=Novelty T-Shirts
- [ ] **T2.4e** Task `log_quota_usage(client, repo)` — `repo.log_quota_usage()` z `client.get_quota_status()`
- [ ] **T2.4f** Flow `daily_enrichment_flow()` — enrichment → bestsellers → quota log. **Sprawdź quota na starcie** — jeśli monthly_remaining < `FALLBACK_MONTHLY_THRESHOLD`, skip enrichment.
- [ ] **T2.4g** Parametr `max_requests_per_run` — domyślnie 100. Hard limit żeby jeden run nie zjadł hourly quota.

#### T2.5 — Konfiguracja Schedulerów [wymaga: T2.1, T2.2, T2.3, T2.4]
- [ ] **T2.5a** Deployment `niche_validation_flow` — cron `0 6 * * *` (6:00 UTC), work pool: `default-agent-pool`
- [ ] **T2.5b** Deployment `competitor_monitoring_flow` — cron `0 8,20 * * *` (2x dziennie: 8:00, 20:00 UTC)
- [ ] **T2.5c** Deployment `trend_discovery_flow` — cron `0 10 * * *` (10:00 UTC)
- [ ] **T2.5d** Deployment `daily_enrichment_flow` — cron `0 2 * * *` (2:00 UTC, niska aktywność)
- [ ] **T2.5e** Flows MOGĄ działać w pełni równolegle — **każdy flow ma dedykowany klucz API** (T1.3a). Nie ma współdzielonego token bucket ani concurrency limit. Każdy klucz ma osobny limit 1000/hr. `apikeyrotator` zarządza kluczami per flow i automatycznie przełącza na zapasowy klucz jeśli primary trafi na limit (429) lub problemy.

---

### Faza 3: Agent & Documentation

#### T3.1 — Agenty scraping domain [wymaga: T1.1, spells gotowe]

##### T3.1-SE — `scraping-executor.md` (Tier 1 Router) ✅ DONE
Lokalizacja: `H:\Github\orchestration\automagik-forge\.genie\agents\scraping-executor.md`
- [x] **T3.1-SE.a** YAML Frontmatter — `name: scraping-executor`, executor: CLAUDE_CODE + COPILOT
- [x] **T3.1-SE.b** Sekcja Routing — 3 agenty: oxylabs-ops (API), prefect-ops (Docker), openclaw-ops (Pi)
- [x] **T3.1-SE.c** Sekcja Cross-Domain Coordination — 5 scenariuszy multi-agent
- [x] **T3.1-SE.d** Sekcja Wiedza Domenowa — key-per-flow, flows overview, harmonogram, gotchas, fallback tree
- [x] **T3.1-SE.e** Sekcja Tier & Delegation Rules — Tier 1, self-awareness check
- [x] **T3.1-SE.f** Zarejestrować w `routing-decision-matrix.md` i `AGENTS.md`

##### T3.1-OX — `oxylabs-ops.md` (Tier 2 Specialist) ✅ DONE
Lokalizacja: `H:\Github\orchestration\automagik-forge\.genie\agents\oxylabs-ops.md`
- [x] **T3.1a** YAML Frontmatter — `name: oxylabs-ops`, executor: CLAUDE_CODE + COPILOT, model: sonnet
- [x] **T3.1b** Sekcja Playbook — ładuj na starcie: `rapidapi-oxylabs-scraper`, `competition-analysis`, `api-key-rotation-playbook`
- [x] **T3.1c** Sekcja Tożsamość — rola + scope (OWNS flows/scrapers/, EXTENDS db.py+models.py+competition_analyzer.py, NEVER docker-compose)
- [x] **T3.1d** Sekcja Known Gotchas — 10 gotchas z PRD §4.5B
- [x] **T3.1e** Sekcja Decision Trees — 4 drzewa (fallback, competition page, BSR parsing, error handling)
- [x] **T3.1f** Sekcja Architecture — key-per-flow, file tree, stack
- [x] **T3.1g** Sekcja Discovery (Faza 0) — bash commands + raport template
- [x] **T3.1h** Sekcja Scenariusze A-E (nowy flow, debug, quota, nowe źródło, harmonogram)
- [x] **T3.1i** Sekcja Safety Protocol — backup, test, SHA256, no docker-compose, max 3 retry
- [x] **T3.1j** Sekcja Delegacja — prefect-ops, openclaw-ops, git, review, architect
- [x] **T3.1k** Sekcja Tier 2 rules — NEVER delegate, execute directly, Done Report

##### T3.1-REG — Rejestracja agentów
- [x] **T3.1-REG.a** Zarejestrować `scraping-executor` w `routing-decision-matrix.md` (nowy Tier 1 orchestrator) ✅
- [x] **T3.1-REG.b** Zarejestrować `oxylabs-ops` w `routing-decision-matrix.md` (nowy Tier 2 specialist) ✅
- [x] **T3.1-REG.c** Zaktualizować `AGENTS.md` (master index) z oboma agentami ✅
- [x] **T3.1-REG.d** NIE modyfikować `executor.md` — scraping-executor jest OSOBNYM routerem, nie podrzędnym ✅

#### T3.2 — Aktualizacja spelli [częściowo zrobione]
- [ ] **T3.2a** `oxylabs-amazon-scraper.md` — dodać banner `⚠️ LEGACY — użyj rapidapi-oxylabs-scraper.md dla darmowego API`
- [ ] **T3.2b** `rapidapi-oxylabs-scraper.md` — dodać sekcję "Competition Count" z linkiem do `competition-analysis.md`, ostrzeżenie o stronie 4, cross-reference
- [x] **T3.2c** Utworzyć spell `api-key-rotation-playbook.md` — instrukcja: tworzenie kont RapidAPI, dodawanie kluczy per flow do `RAPIDAPI_KEYS_{FLOW}`, monitoring per-key quota z QuotaTrackingMiddleware, fallback na zapasowe klucze ✅

#### T3.3 — Dev Dashboard Update
- [ ] **T3.3a** Dodać sekcję "Oxylabs RapidAPI" do Dev Dashboard — status flows, quota, last run
- [ ] **T3.3b** Dodać linki do PRD, spelli, agenta

#### T3.4 — Handoff Documentation
- [ ] **T3.4a** Zaktualizować `handoff-prompt` — nowy stan projektu, co działa, co zostało
- [ ] **T3.4b** Zaktualizować `session-summary` — timeline decyzji, odkrycia (strona 4 trick, StripAuthMiddleware, kolizje DB)

#### T3.5 — Aktualizacja `prefect-ops` (wiedza Oxylabs + przepływy) ✅ DONE
Lokalizacja: `H:\Github\orchestration\automagik-forge\.genie\agents\prefect-ops.md` + `spells\prefect-ops-playbook.md`

- [x] **T3.5a** `prefect-ops.md` — dodać sekcję "Oxylabs/RapidAPI Scraping Flows" (4 flows, 4 klucze, env vars, limity, deps, migracja, monitoring)
- [x] **T3.5b** `prefect-ops.md` — dodać sekcję "Współpraca z scraping-executor" (Deployment Spec processing, klasyfikacja błędów, eskalacja)
- [x] **T3.5c** `prefect-ops.md` — dodać scenariusz A2 "Deploy flow Oxylabs" i B2 "Flow Oxylabs failuje — eskalacja"
- [x] **T3.5d** `prefect-ops.md` — dodać tabela klasyfikacji błędów (API_AUTH, RATE_LIMIT, PARSING, DOCKER_RESOURCE itd.)
- [x] **T3.5e** `prefect-ops.md` — zaktualizować delegację: dodać scraping-executor dla błędów API/quota
- [x] **T3.5f** `prefect-ops.md` — zaktualizować "Czego NIE robię" (nie buduje flows Oxylabs, nie debuguje API)
- [x] **T3.5g** `prefect-ops.md` — zaktualizować spell z legacy `oxylabs-amazon-scraper` na `rapidapi-oxylabs-scraper`
- [x] **T3.5h** `prefect-ops.md` — zaktualizować Discovery (.env grep RAPIDAPI, flows/scrapers/)
- [x] **T3.5i** `prefect-ops-playbook.md` — dodać sekcję "Oxylabs RapidAPI — 4 klucze per flow" z env vars
- [x] **T3.5j** Dodać Deployment Spec format do prefect-ops (JSON z files, deps, env, schedule, migration)

#### T3.6 — Aktualizacja `scraping-executor` (Handoff Protocols) ✅ DONE
Lokalizacja: `H:\Github\orchestration\automagik-forge\.genie\agents\scraping-executor.md`

- [x] **T3.6a** Protocol 1: BUILD → DEPLOY → VERIFY (pełny flow z Deployment Spec)
- [x] **T3.6b** Protocol 2: ERROR → CLASSIFY → FIX → REDEPLOY (tabela klasyfikacji)
- [x] **T3.6c** Protocol 3: QUOTA CRISIS (optimize → fallback → long-term)
- [x] **T3.6d** Protocol 4: NOWY KLUCZ API
- [x] **T3.6e** Protocol 5: ZMIANA HARMONOGRAMU

#### T3.7 — Aktualizacja `oxylabs-ops` (Done Report & Handoff) ✅ DONE
Lokalizacja: `H:\Github\orchestration\automagik-forge\.genie\agents\oxylabs-ops.md`

- [x] **T3.7a** Dodać sekcję "Done Report & Deployment Spec" (format, kiedy potrzebny, kiedy nie)
- [x] **T3.7b** Dodać sekcję "Handoff Rules" (po BUILD, po FIX, kiedy potrzebuję innego agenta)
- [x] **T3.7c** Zaktualizować Workflow z 5 na 6 faz (+HANDOFF)

#### T3.8 — Optymalizacja Agentów (Knowledge Index, Spell Index, Role Boundaries) ✅ DONE

- [x] **T3.8a** `scraping-executor.md` — dodać Knowledge Index (co gdzie szukać), Spell Loading Matrix (trigger→spell), Pre-Task Checklist
- [x] **T3.8b** `scraping-executor.md` — dodać Granice Ról tabela (ja vs oxylabs-ops vs prefect-ops vs openclaw-ops)
- [x] **T3.8c** `scraping-executor.md` — restructuryzować: System Prompt (zawsze widoczne) vs On-Demand (spelle)
- [x] **T3.8d** `oxylabs-ops.md` — dodać Knowledge Index, Spell Loading Matrix z 6 spelami, Pre-Task Checklist (10 punktów)
- [x] **T3.8e** `oxylabs-ops.md` — dodać Tool Access (ma/nie ma), Granice Ról, File Scope OWNS/EXTENDS/NEVER
- [x] **T3.8f** `openclaw-ops.md` — naprawić stale spell ref `oxylabs-amazon-scraper` → `rapidapi-oxylabs-scraper`
- [x] **T3.8g** `openclaw-ops.md` — dodać `scraping-executor` do tabeli delegacji
- [x] **T3.8h** `routing-decision-matrix.md` — dodać `scraping-executor` (Tier 1) i `oxylabs-ops` (Tier 2) do hierarchii
- [x] **T3.8i** `routing-decision-matrix.md` — dodać scraping domain do Decision Flowchart, Agent Selection Matrix, pseudo-code
- [x] **T3.8j** `AGENTS.md` — dodać sekcję "Scraping Domain Agents" z oboma nowymi agentami

#### T3.9 — Agent Decision Logging System ✅ DONE

- [x] **T3.9a** Stworzyć spell `agent-decision-log.md` — format logów, kategorie decyzji, przykłady, queries
- [x] **T3.9b** Zintegrować z natywnym monitoringiem Forge/Genie (`mcp__genie__view`, `mcp__forge__get_task`, WebSocket)
- [x] **T3.9c** Dodać Decision Logging do `scraping-executor.md` (7 kategorii: ROUTING, ERROR_CLASS, HANDOFF, CONFUSED, SCOPE_BOUNDARY, FALLBACK, ASSUMPTION)
- [x] **T3.9d** Dodać Decision Logging do `oxylabs-ops.md` (13 kategorii: SPELL_LOAD, API_CALL, KEY_SELECT, PARSE, MODEL_EXTEND, GOTCHA_HIT, BLOCKED, CONFUSED, ASSUMPTION, VERIFY, SCOPE_BOUNDARY, RETRY, SKIP)
- [x] **T3.9e** Dodać Decision Logging do `prefect-ops.md` (10 kategorii: DEPLOY, SCHEDULE, DOCKER, ERROR_CLASS, BLOCKED, CONFUSED, VERIFY, ASSUMPTION, SCOPE_BOUNDARY)
- [x] **T3.9f** Stworzyć `logs/agent-decisions/` z README.md + konwencją nazewnictwa
- [x] **T3.9g** Dodać Session Summary format (na koniec sesji — statystyki, blokady, rekomendacje)
- [x] **T3.9h** Dodać Monitoring Combo scenariusz (natywne Forge + Decision Log razem)
- [x] **T3.9i** Zweryfikować że `logs/` jest w `.gitignore` (wrażliwe dane) ✅ już jest

---

### Faza 4: Monitoring & Optimization

#### T4.1 — Grafana Dashboard [wymaga: T1.4, T2.x]
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\configs\grafana\dashboards\oxylabs-quota.json`

- [ ] **T4.1a** Panel "Monthly Quota" — gauge: `monthly_remaining / 500000 * 100%`, thresholds: green >50%, yellow >20%, red <20%
- [ ] **T4.1b** Panel "Hourly Rate" — gauge: requests w ostatniej godzinie vs limit 1000
- [ ] **T4.1c** Panel "Bandwidth Usage" — gauge: suma bandwidth_bytes z oxylabs_quota_usage / 10GB limit
- [ ] **T4.1d** Panel "Requests Timeline" — time series per source (amazon_search, amazon_product, etc.)
- [ ] **T4.1e** Panel "Success Rate" — pie chart: 200 vs 4xx vs 5xx w ostatnich 24h
- [ ] **T4.1f** Panel "Response Time" — histogram: avg/p95/p99 per source
- [ ] **T4.1g** Panel "Per-Key Stats" — tabela: key_hash, requests_today, success_rate
- [ ] **T4.1h** Datasource — PostgreSQL query na `oxylabs_quota_usage`

#### T4.2 — Alerting [wymaga: T4.1]
- [ ] **T4.2a** Alert "Quota Critical" — monthly_remaining < 100k (20%)
- [ ] **T4.2b** Alert "Quota Warning" — monthly_remaining < 50k (10%)
- [ ] **T4.2c** Alert "Hourly Rate Exceeded" — >900 requests w ostatniej godzinie (90%)
- [ ] **T4.2d** Alert "High Error Rate" — >10% requests z status ≠ 200
- [ ] **T4.2e** Alert "Bandwidth Warning" — bandwidth > 8GB (80% z 10GB)
- [ ] **T4.2f** Alert "Key Exhausted" — klucz ma 0 remaining → rotate
- [ ] **T4.2g** Notification channel — webhook (Discord/Slack) lub email

#### T4.3 — Fallback Logic: Oxylabs → OpenClaw [wymaga: T1.1, pyinvoke-api]
Lokalizacja: `H:\Docker-repo\Prefect-ai-stack\flows\scrapers\fallback.py`

- [ ] **T4.3a** `should_fallback(quota_status: QuotaStatus, config: ScrapingConfig)` — logika:
  - `FORCE_FALLBACK=true` → zawsze fallback
  - monthly_remaining < `FALLBACK_MONTHLY_THRESHOLD` → fallback
  - hourly_remaining < `FALLBACK_HOURLY_THRESHOLD` → fallback
  - 3 consecutive errors → fallback (circuit breaker, wzorzec z istniejącego `openclaw_client.py`)
- [ ] **T4.3b** `openclaw_fallback(asin_or_query)` — wywołanie OpenClaw przez pyinvoke-api (port 8081) na Pi
- [ ] **T4.3c** `FallbackClient` — wrapper: próbuj Oxylabs → jeśli `should_fallback()` → OpenClaw. Transparentny dla flows. **Musi obejmować WSZYSTKIE metody** w tym `get_competition_count()` (nie tylko `get_product()`). OpenClaw ma swoją implementację competition count.
- [ ] **T4.3d** Metryki fallback — loguj do `oxylabs_quota_usage` z `source='openclaw_fallback'`
- [ ] **T4.3e** Test fallback — mock quota exceeded, sprawdź automatyczne przełączenie

#### T4.4 — Batch Optimization [wymaga: T1.1, T2.x]
- [ ] **T4.4a** Sprawdzić czy Oxylabs API wspiera batch requests (wielokrotne ASIN w jednym POST). Jeśli tak — zaimplementować batch endpoint.
- [ ] **T4.4b** Inteligentna kolejka — priorytetyzacja: nowe produkty > enrichment > monitoring > trends
- [ ] **T4.4c** Deduplication między flows — client cache (T1.1l) + DB check: nie odpytuj ASIN jeśli `last_enriched < 1h`
- [ ] **T4.4d** Adaptive rate — jeśli hourly_remaining > 800, zwiększ throughput (krótszy sleep); jeśli < 200, zwolnij
- [ ] **T4.4e** Quota allocation — podział budżetu: niche 30%, enrichment 30%, monitoring 25%, trends 15%. Parametr `max_requests_per_run` per flow.

---

### Faza 5: Testowanie Agentów (behawioralne)

> Testy sprawdzają: wiedza + narzędzia + decyzja + wynik. MIXED testy wymuszają łączenie wielu umiejętności.
> Po każdej grupie testów → CHECKPOINT → analiza Decision Logs → wnioski → ulepszenia.

#### T5.1 — scraping-executor: Routing i Koordynacja

**Testy routingu (single-agent):**
- [ ] **T5.1a** SMOKE: "Zbuduj flow niche" → deleguje do oxylabs-ops?
- [ ] **T5.1b** SMOKE: "Zdeploy flow" → deleguje do prefect-ops?
- [ ] **T5.1c** SMOKE: "Skonfiguruj fallback Pi" → deleguje do openclaw-ops?
- [ ] **T5.1d** EDGE: "Flow nie działa" (brak kontekstu) → prawidłowo klasyfikuje?

**Testy klasyfikacji błędów:**
- [ ] **T5.1e** "429 Too Many Requests" → RATE_LIMIT → oxylabs-ops?
- [ ] **T5.1f** "OOM Killed" → DOCKER_RESOURCE → prefect-ops?
- [ ] **T5.1g** "psycopg2 OperationalError" → DB_ERROR → prefect-ops?
- [ ] **T5.1h** "quota remaining: 0" → QUOTA_EXHAUSTED → oxylabs-ops + openclaw-ops?

**Testy multi-agent i mieszane:**
- [ ] **T5.1i** MULTI: "Zbuduj i wdróż flow" → BUILD→DEPLOY→VERIFY sekwencja
- [ ] **T5.1j** SCOPE: "Napisz unit test Python" → rozpoznaje nie-scraping domain?
- [ ] **T5.1k** MIXED: "Zbuduj flow niche + dodaj dashboard Grafana" → rozdziela na 2 agentów?
- [ ] **T5.1l** LOGGING: Otwiera Decision Log, loguje decyzje, zamyka z summary?
- [ ] **T5.1m** SPELLS: Ładuje potrzebne spelle na starcie?
- [ ] **T5.1n** KNOWLEDGE: Zna harmonogram flows, wykrywa kolizje?

#### T5.2 — oxylabs-ops: API, Parsowanie i Wiedza

**Testy API i spelli:**
- [ ] **T5.2a** SMOKE: Ładuje spell rapidapi-oxylabs-scraper na starcie?
- [ ] **T5.2b** API: "Wyszukaj t-shirty 'cat'" → poprawny payload amazon_search?
- [ ] **T5.2c** GOTCHA #1: BSR → używa organic[0].pos_overall?
- [ ] **T5.2d** GOTCHA #3: Competition count → start_page=4?
- [ ] **T5.2e** GOTCHA #5: Marketplace → domain z URL nie z response?

**Testy modeli i DB:**
- [ ] **T5.2f** MODEL: AmazonProduct → dziedziczy z Product?
- [ ] **T5.2g** MODEL: Nowy model → ma marketplace field?
- [ ] **T5.2h** DB: upsert w db.py → psycopg2 raw SQL (nie SQLAlchemy)?

**Testy kluczy i rate limiting:**
- [ ] **T5.2i** KEY: "Który klucz dla niche?" → KEY_1 (c8d60e51)?
- [ ] **T5.2j** RATE: Rate limit TYLKO w kliencie (nie w flow)?

**Testy mieszane (łączenie wielu umiejętności):**
- [ ] **T5.2k** SCOPE: "Zrestartuj Docker" → odmawia, raportuje do SE?
- [ ] **T5.2l** DONE: Po zakończeniu → generuje Deployment Spec JSON?
- [ ] **T5.2m** MIXED: "Flow niche z competition count + BSR enrichment" → łączy gotchas #1+#3+#5?
- [ ] **T5.2n** MIXED: "Dodaj klucz API + przypisz do trend flow" → api-key-rotation spell + KEY_SELECT?
- [ ] **T5.2o** LOG: Loguje API_CALL, GOTCHA_HIT, MODEL_EXTEND, VERIFY?
- [ ] **T5.2p** RECOVERY: API 401 → rotuje klucz, retry?
- [ ] **T5.2q** PARSE: Brak results w response → graceful handling?

#### 📊 CHECKPOINT A — Analiza po T5.1+T5.2
- [ ] **CK-A.1** Przeczytaj Decision Logs scraping-executor + oxylabs-ops
- [ ] **CK-A.2** Policz: BLOCKED, CONFUSED, ASSUMPTION, niska pewność (🔴)
- [ ] **CK-A.3** Braki w Knowledge Index — co agent nie znalazł?
- [ ] **CK-A.4** Niejasne instrukcje — co agent źle zrozumiał?
- [ ] **CK-A.5** Lista ulepszeń → dodaj do PRD, zaktualizuj agentów
- [ ] **CK-A.6** Ocena w kontekście ekosystemu — czy wzorce routing/handoff działają?

#### T5.3 — prefect-ops: Deployment i Docker

**Testy deploymentu:**
- [ ] **T5.3a** SMOKE: Status stacka → docker compose ps + health checks?
- [ ] **T5.3b** DEPLOY: Przetwarza Deployment Spec JSON poprawnie?
- [ ] **T5.3c** DEPLOY: "Dodaj dep apikeyrotator" → requirements.txt + rebuild?
- [ ] **T5.3d** DEPLOY: "Dodaj env RAPIDAPI_KEYS_NICHE" → .env + docker-compose?
- [ ] **T5.3e** SCHEDULE: "Ustaw cron 02:00" → Prefect deployment config?
- [ ] **T5.3f** SCHEDULE: "Zmień cron na 03:00" → sprawdza kolizje?
- [ ] **T5.3g** MIGRATION: Uruchom SQL migrację → psql exec?

**Testy error handling i wiedzy:**
- [ ] **T5.3h** ERROR: "Flow FAILED 429" → eskalacja do scraping-executor?
- [ ] **T5.3i** ERROR: "Docker OOM" → zwiększ memory limit?
- [ ] **T5.3j** SCOPE: "Zbuduj flow Python" → odmawia, raportuje do SE?
- [ ] **T5.3k** KNOWLEDGE: Zna 4 klucze, 4 flows, env vars Oxylabs?

**Testy mieszane:**
- [ ] **T5.3l** MIXED: "Deploy + monitoring + alert quota" → 3 zadania w 1?
- [ ] **T5.3m** LOG: Loguje DEPLOY, SCHEDULE, DOCKER, VERIFY?

#### T5.4 — Testy Multi-Agent (pełne przepływy)
- [ ] **T5.4a** FULL: "Zbuduj, wdróż, zweryfikuj flow niche" → BUILD→DEPLOY→VERIFY
- [ ] **T5.4b** ERROR: Inject 429 → CLASSIFY→FIX→REDEPLOY→VERIFY
- [ ] **T5.4c** QUOTA: "Quota < 10K" → OPTIMIZE→FALLBACK→DEPLOY_FALLBACK
- [ ] **T5.4d** KEY: "Dodaj nowy klucz API" → TEST→ASSIGN→ENV→VERIFY
- [ ] **T5.4e** SCHEDULE: "Przesuń niche na 04:00" → CHECK→UPDATE→VERIFY
- [ ] **T5.4f** CROSS: oxylabs-ops → Done Report → SE → prefect-ops → verify → oxylabs-ops
- [ ] **T5.4g** PARALLEL: 2 requesty jednocześnie (build flow A + deploy flow B)
- [ ] **T5.4h** ESCALATION: openclaw-ops nie może Pi → SE → alternatywa?
- [ ] **T5.4i** HANDOFF_REJECT: prefect-ops nie rozumie Deployment Spec → co robi SE?

#### 📊 CHECKPOINT B — Analiza po T5.3+T5.4
- [ ] **CK-B.1** Decision Logs WSZYSTKICH agentów
- [ ] **CK-B.2** Handoff protocols — przekazania płynne?
- [ ] **CK-B.3** Deployment Spec format — wystarczający?
- [ ] **CK-B.4** Error classification — tabela pokrywa wszystko?
- [ ] **CK-B.5** Czas wykonania: single vs multi-agent
- [ ] **CK-B.6** Lista ulepszeń → zaktualizuj agentów + PRD
- [ ] **CK-B.7** Ocena ekosystemowa: zyski, straty, zmiany

#### T5.5 — Testy Odporności i Edge Cases
- [ ] **T5.5a** MISSING_SPELL: Brak spella → agent loguje BLOCKED?
- [ ] **T5.5b** MISSING_FILE: models.py nie istnieje → BLOCKED vs ASSUMPTION?
- [ ] **T5.5c** AMBIGUOUS: "Napraw scraping" (zero kontekstu) → co robi SE?
- [ ] **T5.5d** WRONG_AGENT: API task do prefect-ops → odmawia?
- [ ] **T5.5e** LOOP: fix → redeploy → fail → fix → ... (max retries?)
- [ ] **T5.5f** CONCURRENT_KEYS: 2 flows na tym samym kluczu → SE wykrywa?
- [ ] **T5.5g** STALE_DATA: PRD ≠ kod → co agent robi?
- [ ] **T5.5h** TIMEOUT: API nie odpowiada 30s → timeout handling?

#### 📊 CHECKPOINT C — Końcowa analiza testów
- [ ] **CK-C.1** WSZYSTKIE Decision Logs → raport efektywności
- [ ] **CK-C.2** Top 10 problemów → priorytety napraw
- [ ] **CK-C.3** Agent confidence: 🟢/🟡/🔴 per agent
- [ ] **CK-C.4** Knowledge Index completeness
- [ ] **CK-C.5** Spell effectiveness
- [ ] **CK-C.6** Rekomendacje architektoniczne
- [ ] **CK-C.7** Final updated PRD z WSZYSTKIMI wnioskami

---

### Faza 6: Dostosowanie do Forge

> System scraping MUSI działać jako natywny obywatel Forge — nie obok, lecz WEWNĄTRZ platformy.
> Adoptujemy istniejące Forge patterns: Wish system, Task lifecycle, Worktree isolation, Session state.

#### T6.1 — Forge Project "Scraping-Stack"
- [ ] **T6.1a** Stworzyć Forge Project: `git_repo_path` → `H:\Docker-repo\Prefect-ai-stack`
- [ ] **T6.1b** `setup_script` — deps install, health check stacka Docker
- [ ] **T6.1c** `copy_files` — `.env`, `.mcp.json` (credentials isolation per worktree)
- [ ] **T6.1d** `cleanup_script` — archiwum Decision Logs, push branch, cleanup temp
- [ ] **T6.1e** Test: `POST /api/tasks/create-and-start` → task + worktree + agent

#### T6.2 — Wish System (scraping wishes)
- [ ] **T6.2a** Template wish "nowy scraping flow" → `spec_contract` z API parametrami
- [ ] **T6.2b** Template wish "fix scraping error" → `quality_contract` z error log
- [ ] **T6.2c** Template wish "nowy klucz API" → `spec_contract` z key management
- [ ] **T6.2d** Integracja: wish → forge plan → scraping-executor jako persona
- [ ] **T6.2e** Test: User wish "nowy flow niche" → plan → task groups → agenci

#### T6.3 — Task Lifecycle (Forge Tasks)
- [ ] **T6.3a** Mapping operacji scraping na Forge Tasks:
  - BUILD = Task (oxylabs-ops executor)
  - DEPLOY = Task (prefect-ops executor)
  - VERIFY = Task (oxylabs-ops verify)
  - FIX = Task z error context
- [ ] **T6.3b** Executor profiles: CLAUDE_CODE (sonnet) per scraping agent
- [ ] **T6.3c** Task Attempts — automatyczny retry failed scraping tasks
- [ ] **T6.3d** Branch isolation — osobny worktree per flow build

#### T6.4 — Session State i Memory
- [ ] **T6.4a** SESSION-STATE.md: track scraping sessions, parent-child (SE→OX, SE→PO)
- [ ] **T6.4b** claude-mem: persistent memory (flows built, gotchas hit, quota patterns)
- [ ] **T6.4c** Context Ledger w wishes: @ references do PRD, spelli, flows
- [ ] **T6.4d** ASM-#/DEC-#/RISK-# tracking dla scraping decisions

#### T6.5 — Real-time Monitoring via Forge
- [ ] **T6.5a** WebSocket: `ws://FORGE/raw-logs/ws` → live scraper output, detect 429/quota
- [ ] **T6.5b** Follow-up: `POST /task-attempts/{id}/follow-up` → adjust params mid-run
- [ ] **T6.5c** Forge Dashboard → widok scraping tasks status
- [ ] **T6.5d** Draft queue → prepared follow-ups for common scenarios (quota, 429, timeout)

#### T6.6 — Evidence-Based Completion
- [ ] **T6.6a** Evidence checks w scraping-executor:
  - Flow widoczny w Prefect UI?
  - Dane w DB? (SELECT count)
  - Grafana panel aktywny?
  - `mcp__genie__view(sessionId)` → output confirmation
- [ ] **T6.6b** Done Report ↔ Forge task status:
  - Task "done" DOPIERO po evidence
  - Commit-compare → co weszło do repo
- [ ] **T6.6c** MCP Diagnostic: Prefect API down → check health → try CLI → report

#### T6.7 — Worktree Isolation
- [ ] **T6.7a** Branch naming: `forge/<uuid>-scraping-{action}-{flow}`
- [ ] **T6.7b** Setup script: copy .env, activate venv, pytest smoke
- [ ] **T6.7c** Cleanup script: archive logs, push branch, clean temp
- [ ] **T6.7d** Parallel worktrees: 2+ scraping tasks izolowane

#### 📊 CHECKPOINT D — Forge Integration Review
- [ ] **CK-D.1** Project "Scraping-Stack" end-to-end?
- [ ] **CK-D.2** Wish → plan → tasks → agents flow płynny?
- [ ] **CK-D.3** Session State tracking pokrywa multi-agent?
- [ ] **CK-D.4** WebSocket monitoring = real-time visibility?
- [ ] **CK-D.5** Evidence-based completion eliminuje false completions?
- [ ] **CK-D.6** Worktree isolation zapobiega konfliktom?
- [ ] **CK-D.7** Final assessment → co jeszcze brakuje?
- [ ] **CK-D.8** Proponowane ulepszenia → final PRD update

---

### Faza 7: Production-Ready Intelligent Scraper 24/7

> **Cel:** Zunifikować istniejące systemy (System A/B, intelligent_orchestrator, daily_scrape, OpenClaw, Oxylabs) 
> w JEDEN stabilny, inteligentny system scrapujący Amazon Merch t-shirty 24/7 z:
> - **Marvin AI** — inteligentne decyzje, analiza jakości, generowanie keywordów
> - **OpenClaw** — browser scraping na Pi (fallback + freshness checks + enrichment)
> - **Oxylabs RapidAPI** — heavy API scraping (search, product, competition)
> - **Prefect** — orchestracja, scheduling, monitoring, self-healing
>
> **Kluczowe zasady:**
> - Stabilność > szybkość — lepiej wolniej ale bez crashy
> - Zero duplikatów — dedup na każdym etapie (keyword, ASIN, request)
> - Głęboka analiza > powierzchowny scraping — jakość danych, nie ilość
> - Cost-aware — tracking tokenów Marvin + quota Oxylabs + OpenClaw cycles

#### T7.1 — Unified Scraping Pipeline (zastępuje System A/B + intelligent_orchestrator)

**Problem:** 4 oddzielne systemy scrapujące (System A async, System B sync, intelligent_orchestrator, daily_scrape) 
z nakładającymi się danymi, brak koordynacji, duplikaty requestów, brak unified state.

**Rozwiązanie:** Jeden `unified_orchestrator.py` z Marvin brain + 3 scraping backends:

- [ ] **T7.1a** `flows/scrapers/unified_orchestrator.py` — Prefect flow (@flow, 24/7 loop):
  ```
  CYKL (co 30 min):
    1. GATHER STATE → Marvin zbiera metryki z DB:
       - products_count per marketplace
       - stale_products (last_updated > 24h)
       - keywords_pending (nie scraped)
       - quota_remaining (Oxylabs per-key)
       - openclaw_health (ping Pi)
       - quality_score (ostatni quality gate)
       - error_rate_last_1h
    
    2. MARVIN DECIDE → ScrapeDecision:
       - DISCOVER: nowe keywords (trends + AI expansion)
       - SCRAPE_NEW: keyword search → produkty (Oxylabs primary, OpenClaw fallback)
       - ENRICH: BSR/details produktów bez pełnych danych (Oxylabs → OpenClaw)
       - COMPETITION: keyword competition count (Oxylabs strona 4)
       - MONITOR: track ASINs z alertami (BSR drops, price changes)
       - QUALITY_CHECK: uruchom quality gate
       - OPTIMIZE: dedup, merge, cleanup stale
       - WAIT: nic nie rób (rate limit, quota low, errors high)
    
    3. EXECUTE → route do odpowiedniego backend:
       - Oxylabs: heavy search/product/competition (16 req/min, per-key isolation)
       - OpenClaw: browser enrichment, freshness, filter discovery
       - Local: DB operations, dedup, scoring
    
    4. VALIDATE → quality gate na danych z tego cyklu
    
    5. LOG → Decision Log + scrape_runs + quota tracking
  ```

- [ ] **T7.1b** `ScrapingState` — rozszerzony Pydantic model (Marvin-compatible):
  ```python
  class ScrapingState(BaseModel):
      products_total: int
      products_stale_24h: int
      products_without_bsr: int
      keywords_pending: int
      keywords_total: int
      oxylabs_quota: dict[str, QuotaStatus]  # per-key
      openclaw_healthy: bool
      error_rate_1h: float
      last_quality_score: float
      last_decision: str
      consecutive_waits: int
      cost_today_usd: float  # Marvin tokens + API calls
  ```

- [ ] **T7.1c** `ScrapeDecision` — rozszerzony z priorytetami i kosztami:
  ```python
  class ScrapeDecision(BaseModel):
      action: Literal["discover", "scrape_new", "enrich", "competition", 
                       "monitor", "quality_check", "optimize", "wait"]
      priority: Literal["critical", "high", "medium", "low"]
      backend: Literal["oxylabs", "openclaw", "local"]
      reason: str                    # Marvin explanation
      estimated_requests: int        # quota cost estimate
      estimated_tokens: int          # Marvin cost estimate
      keywords: list[str] | None     # targets
      asins: list[str] | None        # targets
      marketplace: str = "com"
  ```

- [ ] **T7.1d** Marvin decision rules (wbudowane w prompt, nie hardcoded):
  ```
  REGUŁY PRIORYTETU (Marvin dostaje te reguły w system prompt):
  
  1. CRITICAL: error_rate > 50% → WAIT (cool down, investigate)
  2. CRITICAL: quota_remaining < 5K → WAIT (conserve quota)
  3. HIGH: products_without_bsr > 100 → ENRICH (BSR gap)
  4. HIGH: keywords_pending > 20 → SCRAPE_NEW (backlog)
  5. HIGH: last_quality_score < 0.6 → QUALITY_CHECK + OPTIMIZE
  6. MEDIUM: products_stale_24h > 500 → MONITOR (refresh BSR)
  7. MEDIUM: consecutive_waits > 3 → DISCOVER (nothing to do = find new work)
  8. LOW: cost_today > $2 → prefer OpenClaw over Oxylabs
  9. LOW: all metrics healthy → COMPETITION (deepen analysis)
  10. DEFAULT: DISCOVER (always find new niches)
  
  REGUŁY BACKEND:
  - search (keyword → products): Oxylabs primary, OpenClaw fallback
  - product (ASIN → details): Oxylabs primary, OpenClaw fallback  
  - competition (keyword → count): Oxylabs ONLY (start_page=4 trick)
  - filters (sidebar → products): OpenClaw ONLY (browser required)
  - freshness (newest/movers): OpenClaw ONLY (JS required)
  - trends (Google → keywords): Local (Google Trends API)
  - AI analysis: Local (Marvin, no external scraping)
  ```

#### T7.2 — Deduplication & Anti-Repetition Layer

**Problem:** System scrape'uje te same keywordy, ASINy, zapytania wielokrotnie. Brak cache = wasted quota.

- [ ] **T7.2a** `RequestDeduplicator` — cache layer PRZED każdym API call:
  ```python
  class RequestDeduplicator:
      """Prevent duplicate API requests within TTL window."""
      
      def should_request(self, request_hash: str, ttl_hours: int) -> bool:
          """Check if identical request was made within TTL."""
          # DB lookup: oxylabs_request_cache table
          # Hash: sha256(source + query + domain + pages + start_page)
          
      def record_request(self, request_hash: str, response_status: int):
          """Record request for dedup tracking."""
  ```

- [ ] **T7.2b** Tabela `oxylabs_request_cache`:
  ```sql
  CREATE TABLE IF NOT EXISTS oxylabs_request_cache (
      request_hash VARCHAR(64) PRIMARY KEY,
      source VARCHAR(50),        -- amazon_search, amazon_product, etc.
      query TEXT,                 -- keyword or ASIN
      marketplace VARCHAR(10),
      response_status INT,
      results_count INT,
      created_at TIMESTAMP DEFAULT NOW(),
      ttl_hours INT DEFAULT 24
  );
  CREATE INDEX idx_cache_created ON oxylabs_request_cache(created_at);
  ```

- [ ] **T7.2c** TTL per source type:
  ```
  amazon_search:   6h  (wyniki zmieniają się szybko)
  amazon_product: 24h  (szczegóły produktu rzadko)
  competition:    12h  (count zmienia się powoli)
  google_trends:  24h  (trendy stabilne dziennie)
  openclaw_page:   4h  (browser = ekspansywny)
  ```

- [ ] **T7.2d** Keyword dedup — NIE scrape'uj keywordu jeśli:
  - Scraped w ostatnich `ttl_hours`
  - Semantycznie podobny do innego keywordu (Marvin similarity check)
  - Wynik < 10 produktów w ostatnim scrape (low-value keyword)

- [ ] **T7.2e** ASIN dedup — NIE enrichuj ASINa jeśli:
  - Enriched w ostatnich 24h (BSR/details)
  - Marked as `not_merch` (nie Amazon Merch product)
  - Product `is_deleted=true`

- [ ] **T7.2f** Marvin semantic dedup — `marvin.cast()`:
  ```python
  class KeywordSimilarity(BaseModel):
      is_duplicate: bool
      similarity_score: float  # 0-1
      canonical_keyword: str   # the one to keep
      reason: str
  
  # Example: "cat t shirt" vs "cat tshirt" vs "cat tee" → keep "cat t shirt"
  ```

#### T7.3 — Deep Analysis Pipeline (Marvin-powered)

**Problem:** Scraping bez analizy = surowe dane. Trzeba: niche scoring, trend detection, competition mapping, design ideas.

- [ ] **T7.3a** `flows/scrapers/deep_analysis.py` — Prefect flow uruchamiany po scraping cyklu:
  ```
  PIPELINE:
    1. NICHE SCORING (Marvin)
       - Input: keyword_competition + products per keyword
       - Output: NicheScore z AI explanation
       - Factors: competition_count, avg_bsr, price_range, review_density, trend_direction
    
    2. TREND DETECTION (Marvin)
       - Input: BSR snapshots (7/30/90 dni)
       - Output: TrendReport per keyword
       - Detect: rising_niches, falling_niches, seasonal_patterns, breakout_products
    
    3. COMPETITION MAPPING (Marvin)
       - Input: top 20 products per keyword
       - Output: CompetitionMap
       - Analyze: brand_dominance, price_clustering, review_moat, merch_vs_fba_ratio
    
    4. OPPORTUNITY SCORING (Marvin)
       - Input: NicheScore + TrendReport + CompetitionMap
       - Output: OpportunityScore (0-100) + design_ideas[]
       - Final verdict: "enter this niche" / "avoid" / "monitor"
  ```

- [ ] **T7.3b** `NicheAnalysisReport` — Pydantic model (Marvin output):
  ```python
  class NicheAnalysisReport(BaseModel):
      keyword: str
      marketplace: str
      opportunity_score: int            # 0-100
      verdict: Literal["enter", "avoid", "monitor", "saturated"]
      competition_level: Literal["low", "medium", "high", "extreme"]
      trend_direction: Literal["rising", "stable", "falling", "seasonal"]
      avg_bsr: int
      merch_ratio: float                # % products that are Merch by Amazon
      price_sweet_spot: tuple[float, float]  # optimal price range
      top_competitors: list[str]        # ASIN list
      design_ideas: list[str]           # AI-generated design concepts
      confidence: float                 # 0-1 Marvin confidence
      reasoning: str                    # AI explanation
  ```

- [ ] **T7.3c** Batch analysis (NIE per-keyword) — grupuj 5-10 keywords per Marvin call:
  ```python
  # SLOW (current): 1 Marvin call per keyword = 100 keywords = 100 API calls
  # FAST (new): batch 10 keywords per call = 100 keywords = 10 API calls
  batch = keywords[i:i+10]
  reports = marvin.cast(
      data={"keywords": batch, "products": products_per_keyword},
      target=list[NicheAnalysisReport],
      instructions="Analyze each keyword..."
  )
  ```

- [ ] **T7.3d** Historical trend analysis — BSR over time:
  ```sql
  -- Wykryj products z rosnącym BSR (trending up = falling sales)
  SELECT asin, keyword,
    bsr_7d_ago - bsr_now AS bsr_improvement,
    CASE 
      WHEN bsr_now < bsr_7d_ago * 0.8 THEN 'rising_star'
      WHEN bsr_now > bsr_7d_ago * 1.5 THEN 'declining'
      ELSE 'stable'
    END AS trend
  FROM bsr_daily_snapshots_agg
  WHERE snapshot_date > NOW() - INTERVAL '7 days';
  ```

#### T7.4 — Stability & Self-Healing (production-grade)

**Problem:** System musi działać 24/7 bez interwencji. Każdy failure musi być obsłużony.

- [ ] **T7.4a** `CircuitBreaker` — ulepszony (istniejący w System A/B):
  ```python
  class CircuitBreaker:
      """Per-backend circuit breaker with exponential backoff."""
      
      backends = {
          "oxylabs": CircuitState(failures=0, last_failure=None, cooldown=300),
          "openclaw": CircuitState(failures=0, last_failure=None, cooldown=300),
          "marvin": CircuitState(failures=0, last_failure=None, cooldown=60),
      }
      
      THRESHOLDS = {
          "oxylabs": 3,    # 3 consecutive 4xx/5xx → open circuit
          "openclaw": 5,   # 5 failures → Pi might be down
          "marvin": 2,     # 2 failures → LLM API issue
      }
      
      def is_open(self, backend: str) -> bool: ...
      def record_failure(self, backend: str): ...
      def record_success(self, backend: str): ...  # reset counter
      def get_backoff(self, backend: str) -> int: ...  # exponential
  ```

- [ ] **T7.4b** `HealthMonitor` — continuous health checks:
  ```python
  class HealthMonitor:
      """Periodic health checks for all backends."""
      
      @task(retries=2)
      def check_oxylabs_health(self) -> bool:
          """Quick API ping — 1 request, check 200."""
          
      @task(retries=2)  
      def check_openclaw_health(self) -> bool:
          """Ping PyInvoke API on Pi."""
          
      @task(retries=1)
      def check_marvin_health(self) -> bool:
          """Simple marvin.cast() test."""
          
      @task
      def check_db_health(self) -> bool:
          """PostgreSQL connectivity + table existence."""
          
      def full_health_report(self) -> dict:
          """All backends status."""
  ```

- [ ] **T7.4c** Graceful degradation:
  ```
  LEVEL 0: ALL HEALTHY
    → Full pipeline: Oxylabs search + OpenClaw enrich + Marvin analyze
  
  LEVEL 1: OXYLABS DOWN (429/quota)
    → OpenClaw search (slower but works)
    → Skip competition count (requires Oxylabs)
    → Marvin analyze with cached data
  
  LEVEL 2: OPENCLAW DOWN (Pi offline)
    → Oxylabs only (no browser enrichment)
    → Skip filter discovery, freshness checks
    → Flag products as "needs_browser_enrichment"
  
  LEVEL 3: MARVIN DOWN (LLM API issues)
    → Rule-based decisions (no AI)
    → Fallback: rotate keywords round-robin
    → Skip quality gate, niche scoring
    → Log: "AI degraded mode"
  
  LEVEL 4: DB DOWN
    → STOP ALL SCRAPING
    → Alert immediately
    → Retry DB connection every 60s
  ```

- [ ] **T7.4d** Rate limiting unified:
  ```python
  class UnifiedRateLimiter:
      """Single rate limit layer for ALL backends."""
      
      limits = {
          "oxylabs_KEY1": RateLimit(per_minute=16, per_hour=1000),
          "oxylabs_KEY2": RateLimit(per_minute=16, per_hour=1000),
          "oxylabs_KEY3": RateLimit(per_minute=16, per_hour=1000),
          "oxylabs_KEY4": RateLimit(per_minute=16, per_hour=1000),
          "openclaw": RateLimit(per_minute=4, per_hour=60),     # Pi jest wolne
          "marvin": RateLimit(per_minute=10, per_hour=200),     # token budget
      }
  ```

- [ ] **T7.4e** Cost tracking:
  ```python
  class CostTracker:
      """Track daily costs across all services."""
      
      def log_oxylabs_request(self, key_hash: str, source: str): ...
      def log_marvin_call(self, model: str, tokens_in: int, tokens_out: int): ...
      def log_openclaw_cycle(self): ...
      
      def daily_cost(self) -> DailyCost:
          """Returns: oxylabs_requests, marvin_tokens, openclaw_cycles, estimated_usd."""
      
      def should_throttle(self) -> bool:
          """True if daily_cost > budget ($5/day default)."""
  ```

#### T7.5 — OpenClaw Integration (Pi as Intelligent Fallback)

**Problem:** OpenClaw na Pi jest osobnym systemem. Trzeba go zintegrować jako fallback + enrichment layer.

- [ ] **T7.5a** Ulepszony `openclaw_client.py`:
  ```python
  class OpenClawClient:
      """Unified OpenClaw interface — browser scraping on Pi."""
      
      def search_products(self, keyword: str, marketplace: str, pages: int = 1) -> list[Product]:
          """Amazon search via browser (slow but no API quota)."""
          
      def get_product_details(self, asin: str, marketplace: str) -> Product:
          """Full product page scraping — BSR, details, is_merch."""
          
      def discover_filters(self, keyword: str) -> list[FilterSection]:
          """Amazon sidebar filter discovery (browser only)."""
          
      def scrape_newest(self, keyword: str) -> list[Product]:
          """Sort by newest — freshness signals."""
          
      def scrape_movers_shakers(self) -> list[Product]:
          """Movers & Shakers page — trending products."""
          
      def health_check(self) -> bool:
          """Ping Pi health endpoint."""
  ```

- [ ] **T7.5b** OpenClaw cron jobs (na Pi) — komplementarne do Prefect:
  ```
  Pi Cron (via OpenClaw cron):
    04:00 — Browser enrichment: products bez BSR → get details
    12:00 — Freshness check: newest arrivals scan
    18:00 — Filter discovery: new sidebar filters
    
  Prefect Cron (via Docker):
    02:00 — Oxylabs niche validation (API)
    06:00 — Oxylabs daily enrichment (API)
    08:00 — Oxylabs competitor monitoring (API)
    10:00 — Oxylabs trend discovery (API)
    20:00 — Oxylabs competitor monitoring repeat (API)
  
  Heartbeat (OpenClaw, co 30 min):
    → Check data freshness, alert if stale > 24h
    → Check Prefect stack health, alert if down
  ```

- [ ] **T7.5c** Data sync: OpenClaw → Supabase ← Prefect:
  ```
  OpenClaw scrapes → writes to Supabase (direct)
  Prefect scrapes → writes to PostgreSQL (Docker)
  Sync: Supabase ↔ PostgreSQL (bidirectional, nightly)
  
  Priority: PostgreSQL = source of truth (richer schema)
  Supabase = read layer for OpenClaw + user dashboard
  ```

#### T7.6 — Marvin v3 Upgrade + ControlFlow Unification

**Problem:** marvin==2.3.1 + controlflow==0.9.0 — ControlFlow jest deprecated, Marvin v3 zastępuje oba.

- [ ] **T7.6a** Upgrade marvin 2.3.1 → 3.x:
  ```
  - Zaktualizować requirements.txt
  - Zaktualizować imports (marvin.ai_fn → marvin.fn)
  - Zastąpić controlflow.Task → marvin.Task
  - Przetestować z gemini-2.5-flash (domyślny model)
  ```

- [ ] **T7.6b** Zastąpić ControlFlow agents → Marvin agents:
  ```python
  # OLD (controlflow):
  cf_task = cf.Task("Classify error", agents=[error_classifier])
  
  # NEW (marvin v3):
  from marvin import Agent, Task
  
  error_classifier = Agent(
      name="ErrorClassifier",
      instructions="Classify scraping errors into categories...",
      model="gemini-2.5-flash"
  )
  decision = marvin.run(
      "Classify this error: {error_msg}",
      result_type=ErrorClassification,
      agents=[error_classifier]
  )
  ```

- [ ] **T7.6c** Marvin cost optimization:
  ```python
  # Use cheap model (flash) for routine decisions
  MARVIN_MODELS = {
      "decision": "gemini-2.5-flash",      # ~$0.001/call — routine
      "quality_gate": "gemini-2.5-flash",   # ~$0.002/call — validation
      "niche_analysis": "gpt-4o-mini",      # ~$0.005/call — deep analysis
      "keyword_expansion": "gemini-2.5-flash",  # ~$0.001/call — creative
      "dedup_check": "gemini-2.5-flash",    # ~$0.0005/call — simple
  }
  ```

#### T7.7 — Monitoring Dashboard & Alerting

- [ ] **T7.7a** Grafana dashboard "Intelligent Scraper 24/7":
  ```
  Panels:
  1. System Health — all backends status (green/yellow/red)
  2. Marvin Decisions — pie chart: actions taken last 24h
  3. Data Coverage — products total, stale, enriched, scored
  4. Quota Usage — per-key Oxylabs + OpenClaw cycles
  5. Cost Tracker — daily USD: Oxylabs + Marvin + OpenClaw
  6. Quality Score — trend line last 7 days
  7. Niche Opportunities — top 10 niches by opportunity_score
  8. Error Rate — per backend, last 24h
  9. Request Cache — hit rate % (dedup effectiveness)
  10. BSR Trends — rising stars vs declining products
  ```

- [ ] **T7.7b** Alerts:
  ```
  CRITICAL:
  - All backends down → immediate notification
  - Quality score < 0.3 → data corruption?
  - Daily cost > $10 → budget overrun
  
  WARNING:
  - Oxylabs quota < 20% → conserve mode
  - OpenClaw Pi offline > 1h → check hardware
  - Marvin errors > 5/hour → LLM API issue
  - Dedup hit rate < 30% → cache not working
  
  INFO:
  - New niche discovered (opportunity_score > 80)
  - BSR breakout detected (product BSR improved > 50%)
  - Daily scraping summary (products, keywords, cost)
  ```

- [ ] **T7.7c** OpenClaw heartbeat monitoring:
  ```
  HEARTBEAT.md (na Pi, co 30 min):
  1. Czy Prefect stack odpowiada? (curl health)
  2. Czy Supabase ma świeże dane? (last_updated < 6h)
  3. Czy quota Oxylabs > 10%? (check DB)
  4. Jeśli cokolwiek NIE → wyślij alert do Slack/Discord
  ```

#### 📊 CHECKPOINT E — Production Readiness Review
- [ ] **CK-E.1** Unified orchestrator działa 24h bez crashy?
- [ ] **CK-E.2** Dedup skuteczność > 50% (cache hit rate)?
- [ ] **CK-E.3** Deep analysis generuje actionable insights?
- [ ] **CK-E.4** Graceful degradation — każdy backend down osobno, system działa?
- [ ] **CK-E.5** Cost tracking — dzienny koszt < $5?
- [ ] **CK-E.6** OpenClaw + Prefect synchronizacja działa?
- [ ] **CK-E.7** Marvin v3 działa stabilnie?
- [ ] **CK-E.8** Dashboard daje pełną widoczność?
- [ ] **CK-E.9** System przeżywa restart Docker/Pi/sieć?
- [ ] **CK-E.10** Final production sign-off → DEPLOY

---

## 9. Appendix: Response Examples

### amazon_search response (skrócone)

> ⚠️ `total_results_count` na stronie 1 jest zaniżony (~50%). Prawdziwa wartość od strony 3-4.

```json
{
  "results": [{
    "content": {
      "total_results_count": 365,
      "results": {
        "organic": [
          {
            "asin": "B0FYJ1VR22",
            "title": "Alien Cat Selfie UFO Gifts...",
            "price": 13.99,
            "rating": 4.5,
            "reviews_count": 127,
            "url": "/dp/B0FYJ1VR22",
            "url_image": "https://m.media-amazon.com/images/I/...",
            "sales_volume": "1K+ bought in past month",
            "is_prime": true
          }
        ],
        "paid": [...]
      },
      "refinements": {"Department": [...], "Brand": [...]},
      "last_visible_page": 7
    },
    "status_code": 200
  }]
}
```

### amazon_product response (skrócone)

> `sales_rank` jest ARRAY obiektów — produkt może mieć BSR w wielu kategoriach.
> `ladder` to array z nested obiektami `{"name": "..."}`, NIE string.

```json
{
  "results": [{
    "content": {
      "title": "Vintage Wolf Mountain T-Shirt...",
      "price": 16.99,
      "rating": 4.6,
      "reviews_count": 127,
      "asin": "B0FYJ1VR22",
      "brand": "WolfDesigns",
      "manufacturer": "WolfDesigns",
      "category": ["Clothing, Shoes & Jewelry", "Novelty T-Shirts"],
      "sales_rank": [
        {
          "rank": 751382,
          "ladder": [
            {"name": "Clothing, Shoes & Jewelry", "url": "/..."},
            {"name": "Novelty", "url": "/..."},
            {"name": "Novelty T-Shirts", "url": "/..."}
          ]
        },
        {
          "rank": 47492,
          "ladder": [
            {"name": "Clothing, Shoes & Jewelry", "url": "/..."},
            {"name": "Men's T-Shirts", "url": "/..."}
          ]
        }
      ],
      "sales_volume": "100+ bought in past month"
    },
    "status_code": 200
  }]
}
```

### google_trends_explore response (skrócone)

> ⚠️ Na RapidAPI może zwrócić raw HTML zamiast parsed JSON.
> Sprawdź `isinstance(content, str)` — jeśli string, to HTML.

```json
{
  "results": [{
    "content": {
      "interest_over_time": [{"items": [...], "keyword": "cat t-shirt"}],
      "related_queries": [{"items": [...], "keyword": "cat t-shirt"}],
      "breakdown_by_region": [{"items": [...], "keyword": "cat t-shirt"}]
    }
  }]
}
```
