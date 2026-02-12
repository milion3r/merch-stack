# 🚀 Quick Start Guide - Keyword Discovery Workflow

## Installation

```bash
# 1. Install dependencies
pip install prefect marvin supabase requests python-dotenv pytrends

# 2. Set up environment variables in .env
OPENAI_API_KEY=sk-proj-...
APIFY_TOKEN=apify_api_...
SUPABASE_URL=https://...
SUPABASE_SERVICE_ROLE_KEY=eyJ...
```

## Basic Usage

### Run with Default Seeds

```bash
python flows/keyword_discovery_flow.py
```

### Run with Custom Seeds

```python
from flows.keyword_discovery_flow import keyword_discovery_flow

keyword_discovery_flow(
    seed_keywords=[
        "funny dog mom",
        "sarcastic nurse", 
        "teacher life",
        "coffee addict"
    ]
)
```

## How It Works

```
Input: "sarcastic nurse"
    ↓
[Google Trends] → Related queries (free)
    ↓
[Filter] → Unique base niches ("sarcastic nurse")
    ↓
[Amazon API] → What people search ("sarcastic nurse pens", "sarcastic nurse badge")
    ↓
[Blacklist] → Skip protected terms (fast)
    ↓
[Trademark] → USPTO check (RapidAPI)
    ↓
[AI Analysis] → Score 0-100 + design ideas
    ↓
[Save] → Supabase (if score ≥ 60)
```

## Expected Output

```
📍 Processing Seed: sarcastic nurse
🌍 [Trends] Fetching broad ideas...
📉 Reduced 15 trends to 3 unique base niches
👉 Drilling down into niche: 'sarcastic nurse'
🛒 [Amazon API] Found 8 specific terms
✨ Found 5 valid T-shirt sub-niches
✅ SAVED: 'sarcastic nurse' (Score: 95)
✅ SAVED: 'sarcastic nurse pens' (Score: 85)
```

## View Results

### Query Supabase

```python
from supabase import create_client

supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
results = supabase.table("niche_keywords")\
    .select("*")\
    .gte("ai_score", 80)\
    .order("ai_score", desc=True)\
    .execute()

for niche in results.data:
    print(f"{niche['keyword']}: {niche['ai_score']}/100")
    print(f"  Category: {niche['ai_niche_category']}")
    print(f"  Ideas: {niche['ai_design_ideas']}")
```

## Troubleshooting

### No Results Found

- **Check**: AI score threshold (default 60)
- **Fix**: Lower threshold in `keyword_discovery_flow.py` line ~245

### Google Trends Returns 0

- **Normal**: Not all keywords have trend data
- **Workflow**: Automatically uses seed as fallback

### Apify Errors

- **Check**: Token is valid and has credits
- **Check**: Payload uses `"query"` not `"keyword"`

### Trademark False Positives

- **Fix**: Add terms to blacklist in `flows/trademark_blacklist.py`

## Configuration

### Change T-Shirt Filter

Edit `flows/tshirt_niche_filter.py`:

```python
NON_TSHIRT_PRODUCTS = [
    'hoodie',  # Remove to allow hoodies
    'socks',
    # ...
]
```

### Change AI Threshold

Edit `flows/keyword_discovery_flow.py`:

```python
if ai_analysis.get('score', 0) < 60:  # Change here
```

### Add More Blacklist Terms

Edit `flows/trademark_blacklist.py`:

```python
PROTECTED_BRANDS = [
    "nike", "adidas",
    "your-brand-here",  # Add your terms
]
```

## Next Steps

1. **Review Results**: Check Supabase for high-scoring niches
2. **Design**: Use AI design ideas as starting point
3. **Validate**: Check competition on Amazon
4. **Create**: Generate designs with Midjourney/DALL-E
5. **Upload**: List on Merch by Amazon, Redbubble, etc.

## Support

- **Documentation**: `flows/KEYWORD_DISCOVERY_README.md`
- **Issues**: GitHub Issues
- **Updates**: Check `git log` for latest changes

---

**Happy Niche Hunting! 🎯**
