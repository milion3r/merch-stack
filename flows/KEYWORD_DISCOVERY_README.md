# Keyword Discovery Workflow - T-Shirt Niche Finder

## 📋 Overview

Sequential workflow for discovering profitable T-shirt niches using:

- **Google Trends** (Free) - Broad discovery
- **Amazon Autocomplete API** (Apify) - Specific validation
- **AI Analysis** (OpenAI) - Niche scoring
- **Trademark Check** (RapidAPI) - Legal safety

## 🎯 Workflow Logic

```
Seed Keyword (e.g., "sarcastic nurse")
    ↓
1. Google Trends → Broad related queries
    ↓
2. Filter & Deduplicate → Unique base niches
    ↓
3. For each base niche:
    ↓
    Amazon Autocomplete (Apify) → What people actually search
    ↓
    Filter for T-shirt relevance
    ↓
    Blacklist Check → Skip protected terms
    ↓
    Trademark Check → USPTO/RapidAPI
    ↓
    AI Analysis → Score 0-100
    ↓
    Competition Scraping → Amazon data
    ↓
    Save to Supabase (if score ≥ 60)
```

## 🔑 Required Environment Variables

```bash
# AI/LLM
OPENAI_API_KEY=sk-proj-...

# Apify (Amazon Autocomplete)
APIFY_TOKEN=apify_api_...

# Trademark Check
# (Hardcoded in flow, but can be moved to .env)
RAPIDAPI_KEY=...

# Database
SUPABASE_URL=https://...
SUPABASE_SERVICE_ROLE_KEY=eyJ...

# Optional
SCRAPE_DO_TOKEN=...  # For competition data
```

## 📦 Dependencies

```bash
pip install prefect marvin supabase requests python-dotenv pytrends
```

## 🚀 Usage

### Basic Run

```bash
python flows/keyword_discovery_flow.py
```

### Custom Seeds

```python
from flows.keyword_discovery_flow import keyword_discovery_flow

keyword_discovery_flow(
    seed_keywords=["funny dog mom", "sarcastic nurse", "teacher life"]
)
```

### Deploy to Prefect Cloud

```bash
prefect deploy flows/keyword_discovery_flow.py:keyword_discovery_flow \
    --name "T-Shirt Niche Discovery" \
    --pool default-agent-pool
```

## 📊 Output Schema (Supabase)

Table: `niche_keywords`

| Column | Type | Description |
|--------|------|-------------|
| `keyword` | text | The discovered niche keyword |
| `source` | text | Discovery path (e.g., "trends_broad_to_amazon_specific") |
| `trademark_status` | text | "Safe", "Manual Review", or "Trademarked" |
| `trademark_details` | text | Details from USPTO/RapidAPI |
| `ai_score` | integer | 0-100 (likelihood of selling) |
| `ai_niche_category` | text | "Funny", "Occupations", "Hobbies", etc. |
| `ai_design_ideas` | jsonb | Array of 3 design prompts |
| `competition_count` | integer | Number of competing products |
| `top_competitor_titles` | jsonb | Sample competitor titles |

## 🛠️ Key Components

### 1. Google Trends Scraper (`scrapers/google_trends_scraper.py`)

- **Free** alternative to Apify
- Uses `pytrends` library
- Fetches related queries and rising topics

### 2. Amazon Autocomplete (Apify Actor)

- **Actor**: `pintostudio/amazon-search-autocomplete-scraper`
- **Endpoint**: `run-sync-get-dataset-items`
- Returns what people actually type in Amazon search

### 3. T-Shirt Filter (`flows/tshirt_niche_filter.py`)

- Removes non-T-shirt products (hoodies, mugs, socks, etc.)
- Deduplicates base niches ("dog mom" vs "dog mom shirt")
- Extracts core niche concept

### 4. Trademark Blacklist (`flows/trademark_blacklist.py`)

- **Fast pre-filter** before API calls
- Blocks:
  - Sports teams (NFL, NBA, MLB, etc.)
  - Celebrities & public figures
  - Major brands (Nike, Disney, etc.)
  - Universities

### 5. AI Analysis (Marvin + OpenAI)

- Scores niche potential (0-100)
- Categorizes niche type
- Generates 3 design ideas

## 📈 Example Results

```
Seed: "sarcastic nurse"
├─ Google Trends: 0 results (fallback to seed)
├─ Base Niche: "sarcastic nurse"
└─ Amazon Autocomplete:
    ├─ ✅ "sarcastic nurse" (Score: 95)
    ├─ ✅ "sarcastic nurse pens" (Score: 85)
    ├─ ✅ "sarcastic nurse badge reel" (Score: 80)
    └─ ⛔ "sarcastic nurse hoodie" (Filtered - not T-shirt)
```

## 🔧 Configuration

### Adjust Filtering Strictness

Edit `flows/tshirt_niche_filter.py`:

```python
# To allow more product types
NON_TSHIRT_PRODUCTS = [
    'hoodie',  # Remove this line to allow hoodies
    'socks',
    # ...
]

# To change max results per seed
base_niches = filter_keywords_for_tshirts(
    broad_trends, 
    max_results=20  # Increase for more niches
)
```

### Adjust AI Score Threshold

Edit `flows/keyword_discovery_flow.py`:

```python
if ai_analysis.get('score', 0) < 60:  # Change threshold here
    logger.info(f"📉 Low Score: {keyword}")
    continue
```

## 🐛 Troubleshooting

### Google Trends Returns 0 Results

- **Cause**: Niche too specific or no trend data
- **Solution**: Workflow uses seed as fallback automatically

### Apify Error: "Field input.query is required"

- **Cause**: Wrong payload format
- **Solution**: Ensure payload uses `"query"` not `"keyword"`

### Rate Limiting

- **Trademark API**: 500 requests/month (free tier)
- **Apify**: Check your plan limits
- **Solution**: Add `time.sleep()` between requests

### No Results Saved

- Check AI score threshold (default: 60)
- Verify trademark blacklist isn't too strict
- Check Supabase connection

## 💰 Cost Breakdown

| Service | Cost | Usage |
|---------|------|-------|
| Google Trends | **FREE** | Unlimited |
| Amazon Autocomplete (Apify) | **$5/month** | ~1000 searches |
| OpenAI API | **~$0.01/niche** | GPT-4o |
| RapidAPI (Trademark) | **FREE** | 500 req/month |
| Supabase | **FREE** | Hobby tier |

**Total**: ~$5-10/month for 1000+ niches

## 📝 Notes

- **Deduplication**: Workflow automatically collapses variants (e.g., "dog mom", "dog mom shirt", "dog mom tshirt" → "dog mom")
- **Sequential Logic**: Each seed → Trends → Filter → Amazon → Analyze (not parallel)
- **Blacklist First**: Fastest filter to avoid wasting API calls
- **T-Shirt Focus**: Designed specifically for POD T-shirt businesses

## 🔗 Related Files

- `flows/keyword_discovery_flow.py` - Main workflow
- `flows/tshirt_niche_filter.py` - Product type filter
- `flows/trademark_blacklist.py` - Protected terms list
- `scrapers/google_trends_scraper.py` - Free Google Trends scraper
- `scrapers/amazon_autocomplete_scraper.py` - Free Amazon scraper (backup)

## 📄 License

MIT License - See main repository LICENSE file

## 🤝 Contributing

1. Fork the repository
2. Create feature branch (`git checkout -b feature/amazing-feature`)
3. Commit changes (`git commit -m 'Add amazing feature'`)
4. Push to branch (`git push origin feature/amazing-feature`)
5. Open Pull Request

---

**Last Updated**: 2025-01-21  
**Version**: 1.0.0  
**Author**: AI Stack Team
