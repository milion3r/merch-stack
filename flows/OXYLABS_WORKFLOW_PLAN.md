# Plan Workflow: Oxylabs Amazon Scraper via RapidAPI

## 📋 Cel
Stworzenie Prefect workflow do scrapowania danych Amazon (produkty, BSR, konkurencja) używając Oxylabs API przez RapidAPI.

## 🎯 Use Cases

### 1. **Niche Validation Workflow**
Dla znalezionej niszy (z keyword discovery), sprawdź:
- Ile produktów konkuruje w tej niszy
- Jakie są ich ceny, rating, reviews
- Jaki jest BSR (Best Seller Rank) top produktów
- Czy nisza jest nasycona czy ma potencjał

### 2. **Competitor Analysis Workflow**
Dla danego ASIN:
- Pobierz szczegóły produktu (BSR, price, reviews)
- Znajdź podobne produkty (przez search z title)
- Porównaj metryki (BSR, price, reviews)
- Zapisz do Supabase dla analizy

### 3. **Trend Monitoring Workflow**
Dla listy nisz:
- Codzienne sprawdzanie top 10 produktów
- Śledzenie zmian BSR
- Alertowanie o nowych konkurentach
- Wykrywanie trendów wzrostowych

## 🏗️ Architektura Workflow

```
┌─────────────────────────────────────────────────────────────┐
│                    Prefect Workflow                         │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  1. Input: Niche Keyword / ASIN                            │
│     ↓                                                       │
│  2. [Task] Search Amazon (Oxylabs via RapidAPI)            │
│     ↓                                                       │
│  3. [Task] Parse Results (ASIN, Title, Price, Rating)      │
│     ↓                                                       │
│  4. [Task] Get Product Details (BSR, Reviews)              │
│     ↓                                                       │
│  5. [Task] Calculate Metrics (Avg BSR, Competition Score)  │
│     ↓                                                       │
│  6. [Task] Save to Supabase                                │
│     ↓                                                       │
│  7. Output: Niche Analysis Report                          │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

## 📦 Komponenty do Stworzenia

### 1. **RapidAPI Oxylabs Client** (`scrapers/oxylabs_rapidapi_client.py`)

```python
class OxylabsRapidAPIClient:
    """Client for Oxylabs Amazon Scraper via RapidAPI"""
    
    def __init__(self, api_keys: List[str]):
        self.api_keys = api_keys
        self.host = "amazon-data-scraper-api3.p.rapidapi.com"
        self.base_url = f"https://{self.host}/queries"
    
    def search_products(self, query: str, geo_location: str = "60607", 
                       domain: str = "com", pages: int = 1) -> Dict:
        """Search Amazon products"""
        
    def get_product_details(self, asin: str, geo_location: str = "60607",
                           domain: str = "com") -> Dict:
        """Get product details including BSR"""
        
    def _choose_key(self) -> str:
        """Random key rotation"""
        
    def _post_with_retry(self, payload: Dict, max_retries: int = 3) -> Dict:
        """POST with exponential backoff for 429 errors"""
```

### 2. **Niche Validation Flow** (`flows/niche_validation_flow.py`)

```python
@flow(name="Niche Validation via Oxylabs")
def niche_validation_flow(niche_keyword: str):
    """
    Validates a niche by analyzing Amazon competition
    
    Steps:
    1. Search Amazon for niche keyword
    2. Get top 10 products
    3. Fetch BSR for each product
    4. Calculate competition metrics
    5. Save to Supabase
    """
    
    # Tasks:
    - search_amazon_products(niche_keyword)
    - extract_top_products(search_results, limit=10)
    - fetch_product_details_batch(asins)
    - calculate_niche_metrics(product_details)
    - save_niche_analysis(metrics)
```

### 3. **Competitor Monitoring Flow** (`flows/competitor_monitoring_flow.py`)

```python
@flow(name="Competitor Monitoring")
def competitor_monitoring_flow(tracked_asins: List[str]):
    """
    Daily monitoring of competitor products
    
    Steps:
    1. Fetch current details for tracked ASINs
    2. Compare with historical data
    3. Detect BSR changes
    4. Alert on significant changes
    """
```

### 4. **Database Schema** (Supabase)

```sql
-- Table: amazon_products
CREATE TABLE amazon_products (
    id SERIAL PRIMARY KEY,
    asin TEXT UNIQUE NOT NULL,
    title TEXT,
    price DECIMAL,
    rating DECIMAL,
    reviews_count INTEGER,
    bsr INTEGER,
    bsr_category TEXT,
    brand TEXT,
    seller TEXT,
    url TEXT,
    image_url TEXT,
    last_updated TIMESTAMP DEFAULT NOW(),
    created_at TIMESTAMP DEFAULT NOW()
);

-- Table: niche_analysis
CREATE TABLE niche_analysis (
    id SERIAL PRIMARY KEY,
    niche_keyword TEXT NOT NULL,
    total_products INTEGER,
    avg_price DECIMAL,
    avg_rating DECIMAL,
    avg_reviews INTEGER,
    avg_bsr INTEGER,
    competition_score INTEGER, -- 0-100
    opportunity_score INTEGER, -- 0-100
    top_asins JSONB,
    analyzed_at TIMESTAMP DEFAULT NOW()
);

-- Table: competitor_tracking
CREATE TABLE competitor_tracking (
    id SERIAL PRIMARY KEY,
    asin TEXT NOT NULL,
    bsr INTEGER,
    price DECIMAL,
    reviews_count INTEGER,
    rating DECIMAL,
    tracked_at TIMESTAMP DEFAULT NOW()
);
```

## 🔑 Konfiguracja (.env)

```bash
# Oxylabs via RapidAPI
RAPIDAPI_KEYS=key1,key2,key3  # Rotacja kluczy
RAPIDAPI_HOST=amazon-data-scraper-api3.p.rapidapi.com

# Supabase
SUPABASE_URL=https://mlqltnfqzjovjwpvjpbi.supabase.co
SUPABASE_SERVICE_ROLE_KEY=eyJ...

# Workflow Settings
DEFAULT_GEO_LOCATION=60607  # Chicago ZIP
DEFAULT_DOMAIN=com
MAX_PRODUCTS_PER_NICHE=10
```

## 📊 Metryki i Scoring

### Competition Score (0-100)
```python
def calculate_competition_score(products: List[Dict]) -> int:
    """
    Lower score = less competition = better opportunity
    
    Factors:
    - Number of products (more = higher score)
    - Average BSR (lower BSR = higher competition)
    - Average reviews (more reviews = established market)
    - Price variance (high variance = opportunity)
    """
    
    # Example:
    # 0-20: Low competition (great opportunity)
    # 21-50: Medium competition (good opportunity)
    # 51-80: High competition (saturated)
    # 81-100: Very high competition (avoid)
```

### Opportunity Score (0-100)
```python
def calculate_opportunity_score(niche_data: Dict) -> int:
    """
    Higher score = better opportunity
    
    Factors:
    - Competition score (inverse)
    - Average price (higher = better margins)
    - Average BSR (sweet spot: 50k-200k)
    - Review count (not too high, not too low)
    """
```

## 🚀 Implementacja - Fazy

### Faza 1: Core Client (1-2h)
- [ ] Stwórz `OxylabsRapidAPIClient`
- [ ] Implementuj `search_products()`
- [ ] Implementuj `get_product_details()`
- [ ] Dodaj key rotation
- [ ] Dodaj retry logic dla 429

### Faza 2: Basic Flow (2-3h)
- [ ] Stwórz `niche_validation_flow.py`
- [ ] Implementuj tasks:
  - [ ] `search_amazon_products`
  - [ ] `extract_top_products`
  - [ ] `fetch_product_details_batch`
  - [ ] `calculate_niche_metrics`
  - [ ] `save_to_supabase`

### Faza 3: Database Integration (1h)
- [ ] Stwórz tabele w Supabase
- [ ] Implementuj upsert logic
- [ ] Dodaj indeksy (ASIN, niche_keyword)

### Faza 4: Advanced Features (2-3h)
- [ ] Competitor monitoring flow
- [ ] Historical tracking
- [ ] Alerting system
- [ ] Dashboard queries

### Faza 5: Integration (1h)
- [ ] Połącz z keyword discovery workflow
- [ ] Auto-validate niches z AI score > 80
- [ ] Zapisz wyniki do unified dashboard

## 🔗 Integracja z Istniejącym Workflow

### Rozszerzenie Keyword Discovery Flow

```python
@flow(name="Enhanced Keyword Discovery with Validation")
def enhanced_keyword_discovery_flow(seed_keywords: List[str]):
    # ... existing logic ...
    
    for keyword in tshirt_niches:
        # ... existing checks ...
        
        if ai_analysis.get('score', 0) >= 80:
            # NEW: Validate with Amazon data
            amazon_validation = niche_validation_flow(keyword)
            
            if amazon_validation['opportunity_score'] >= 60:
                logger.info(f"🎯 HIGH OPPORTUNITY: {keyword}")
                # Save with priority flag
```

## 💰 Koszty

| Komponent | Koszt | Limit |
|-----------|-------|-------|
| RapidAPI Oxylabs | $50/month | 10,000 requests |
| Supabase | FREE | Hobby tier |
| Prefect | FREE | Cloud free tier |

**Optymalizacja kosztów:**
- Cache results (24h TTL)
- Batch requests
- Prioritize high-score niches only

## 🧪 Testowanie

### Unit Tests
```python
# tests/test_oxylabs_client.py
def test_search_products():
    client = OxylabsRapidAPIClient(["test_key"])
    results = client.search_products("funny cat shirt")
    assert len(results) > 0
    assert 'asin' in results[0]
```

### Integration Test
```bash
# Test full flow with real API
python -m pytest tests/test_niche_validation_flow.py -v
```

## 📝 Dokumentacja

Stwórz:
- `flows/OXYLABS_WORKFLOW_README.md` - Główna dokumentacja
- `flows/OXYLABS_QUICK_START.md` - Quick start guide
- `docs/API_REFERENCE_OXYLABS.md` - API reference

## 🎯 Success Criteria

✅ Workflow może:
1. Wyszukać produkty dla danej niszy
2. Pobrać BSR dla top 10 produktów
3. Obliczyć competition score i opportunity score
4. Zapisać wyniki do Supabase
5. Zintegrować się z keyword discovery flow
6. Obsłużyć rate limiting (429)
7. Rotować klucze API

## 📅 Timeline

- **Dzień 1**: Faza 1-2 (Core client + Basic flow)
- **Dzień 2**: Faza 3-4 (Database + Advanced features)
- **Dzień 3**: Faza 5 + Testing + Documentation

**Total**: 3 dni (8-10h pracy)

---

## 🚦 Następne Kroki

1. ✅ Przeanalizowano dokument TRAE_KNOWLEDGE
2. ⏳ Stworzenie planu (DONE)
3. 🔜 Implementacja `OxylabsRapidAPIClient`
4. 🔜 Implementacja `niche_validation_flow`
5. 🔜 Testowanie i dokumentacja

**Czy zaczynamy implementację?**
