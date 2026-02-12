# Amazon Christmas T-Shirt Scraper - Complete Workflows

## 🎯 Overview

Intelligent 24/7 scraping system using 3 Apify APIs:
1. **Amazon Search Autocomplete** ($0.003/result) - Discover trending keywords
2. **Amazon Search Scraper** ($0.0001/product) - Find product ASINs
3. **Amazon Products & Bestsellers Scraper** ($0.0001/result) - Get BSR + details

## 📊 Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    CONTINUOUS 24/7 WORKFLOW                     │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  STEP 1: Keyword Discovery (Amazon Autocomplete)                │
│  - 50 Christmas seed terms × 3 product types = 150 queries      │
│  - Rate limit: 2s between calls                                 │
│  - Cache: 6 hours                                               │
│  - Output: 500-1000 unique t-shirt keywords                     │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  STEP 2: Search & Collect ASINs (Amazon Search)                 │
│  - Process 50 keywords/iteration                                │
│  - 15 ASINs per keyword = 750 ASINs/iteration                   │
│  - Rate limit: 2s between searches                              │
│  - Cache: 3 hours                                               │
│  - Output: ~750 unique ASINs                                    │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  STEP 3: Product Details Scraper (curious_coder/amazon-scraper) │
│  - Batch size: 50 ASINs                                         │
│  - Extract: title, price, rating, BSR, image                    │
│  - **CRITICAL: BSR required** (skip if missing)                 │
│  - Rate limit: 5s between batches                               │
│  - Cache: 1 hour                                                │
│  - Output: Products with BSR                                    │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  STEP 4: Supabase Sync (Upsert)                                 │
│  - Check existing products by ASIN                              │
│  - INSERT new products (with BSR required)                      │
│  - UPDATE existing: price + BSR history                         │
│  - Track: price_history[], bsr_history[]                        │
└─────────────────────────────────────────────────────────────────┘
```

## 🗄️ Database Schema

See `schema.sql` - 17 fields including:
- **ASIN** (Primary Key)
- **Title** (Required)
- **BSR Overall** (Required - cannot be NULL!)
- Price, Rating, Review Count
- BSR History (JSONB array)
- Price History (JSONB array)
- Keywords (JSONB array)

## 🚀 Quick Start

### 1. Setup Database

```bash
# Create database
psql -U postgres -c "CREATE DATABASE christmas_scraper;"

# Create schema
psql -U test -d christmas_scraper -f schema.sql
```

### 2. Configure Environment

```bash
# Copy example
cp .env.example .env

# Edit .env
APIFY_TOKEN=YOUR_APIFY_TOKEN
DB_HOST=localhost
DB_PORT=5432
DB_NAME=christmas_scraper
DB_USER=test
DB_PASSWORD=test
```

### 3. Run Workflow

```bash
# Test with 2 iterations
python3 complete_variant_01_mens_christmas.py

# Production (infinite loop)
# Edit max_iterations=None in __main__
```

## 📝 10 Workflow Variants

Each variant focuses on different Christmas t-shirt niches:

| Variant | Niche | Seed Terms Focus |
|---------|-------|------------------|
| 01 | Mens Christmas | Men's specific terms |
| 02 | Womens Holiday | Women's specific terms |
| 03 | Funny Christmas | Humor, jokes |
| 04 | Ugly Sweater | Ugly sweater related |
| 05 | Santa Claus | Santa focused |
| 06 | Kids Christmas | Kids/family |
| 07 | Couples Christmas | Matching couples |
| 08 | Graphic Tees | Graphic designs |
| 09 | Holiday Polo | Polo shirts |
| 10 | Long Sleeve | Long sleeve |

## 🎛️ Configuration

### Batch Sizes

```python
BATCH_SIZE_KEYWORDS = 50  # Keywords per iteration
BATCH_SIZE_ASINS = 50     # ASINs per product details batch
```

### Rate Limits

```python
# Step 1: Autocomplete
time.sleep(2)  # 2s between calls

# Step 2: Search
time.sleep(2)  # 2s between searches

# Step 3: Product Details
time.sleep(5)  # 5s between batches

# Step 4: Between iterations
time.sleep(30-60)  # Adaptive (based on success rate)
```

### Caching

```python
# Step 1: Autocomplete
cache_expiration=timedelta(hours=6)

# Step 2: Search
cache_expiration=timedelta(hours=3)

# Step 3: Product Details
cache_expiration=timedelta(hours=1)
```

## 📊 Expected Performance

### Iteration Metrics (50 keywords)
- **Duration**: ~15-20 minutes
- **ASINs Collected**: ~750
- **Products with BSR**: ~600-700 (85-95% have BSR)
- **New Products**: ~200-300/iteration (first run)
- **Updated Products**: ~400-500/iteration (subsequent runs)

### Daily Stats (1 workflow, 24 hours)
- **Iterations**: ~70 (20min each)
- **Keywords Processed**: ~3,500
- **ASINs Collected**: ~50,000
- **Products Scraped**: ~40,000
- **Database Inserts**: ~5,000-10,000 new products
- **Database Updates**: ~30,000-35,000 updates

### Cost Estimate (1 day, 1 workflow)
- **Autocomplete**: 3,500 × $0.003 = $10.50
- **Search**: 50,000 × $0.0001 = $5.00
- **Product Details**: 40,000 × $0.0001 = $4.00
- **Total**: ~$20/day per workflow

### 10 Workflows (24 hours)
- **Total Products**: ~400,000 scraped
- **Unique Products**: ~100,000 (deduped)
- **Cost**: ~$200/day

## ⚠️ Critical BSR Requirement

**Products WITHOUT BSR are SKIPPED!**

```python
# In scrape_product_details():
if not bsr_overall:
    logger.warning(f"Skipping {asin} - no BSR found")
    continue  # SKIP!
```

BSR extracted from `bestSellersRank` array:
```json
{
  "bestSellersRank": [
    {
      "rank": "23668",
      "categoryName": "Health & Household",
      "link": "/gp/bestsellers/hpc/ref=pd_zg_ts_hpc"
    }
  ]
}
```

## 🧪 Testing

### Test Individual Steps

```bash
# Test Step 1: Keyword Discovery
python3 -c "
from complete_variant_01_mens_christmas import *
keywords = generate_seed_queries()
print(f'Seeds: {len(keywords)}')
"

# Test Step 2: Search ASINs
python3 -c "
from complete_variant_01_mens_christmas import *
asins = search_amazon_keyword('christmas t-shirt mens', 15)
print(f'ASINs: {len(asins)}')
"

# Test Step 3: Product Details (BSR!)
python3 -c "
from complete_variant_01_mens_christmas import *
products = scrape_product_details(['B0DGM1P87W'])
print(f'Products: {len(products)}')
if products:
    print(f'BSR: {products[0][\"bsr_overall\"]}')
"
```

### Test Full Workflow (2 iterations)

```bash
# Run __main__ with max_iterations=2
python3 complete_variant_01_mens_christmas.py
```

Expected output:
```
🎄 MENS-CHRISTMAS-TSHIRT-SCRAPER - CONTINUOUS MODE 🎁
================================================================================

🔄 ITERATION 1
🔍 PHASE 1: Keyword Discovery...
✅ Keyword pool: 847 unique keywords
📋 Processing keyword batch: 50 keywords
🔎 PHASE 2: Search ASINs...
✅ Collected 738 unique ASINs
📦 PHASE 3: Product Details (BSR)...
✅ Scraped 612 products with BSR
💾 PHASE 4: Supabase Sync...
✅ Synced: 289 inserted, 323 updated

✅ ITERATION 1 COMPLETE
  Duration: 18.3 min
  Products: 612
  TOTAL: Inserted 289, Updated 323
```

## 📈 Monitoring

### Check Database Stats

```sql
-- Total products
SELECT COUNT(*) FROM amazon_products;

-- Products by BSR range
SELECT 
    CASE 
        WHEN bsr_overall < 1000 THEN 'Top 1000'
        WHEN bsr_overall < 10000 THEN 'Top 10K'
        WHEN bsr_overall < 100000 THEN 'Top 100K'
        ELSE '100K+'
    END AS bsr_range,
    COUNT(*) AS count
FROM amazon_products
GROUP BY bsr_range
ORDER BY bsr_range;

-- Products with price history
SELECT 
    asin, 
    title,
    jsonb_array_length(price_history) AS price_updates,
    jsonb_array_length(bsr_history) AS bsr_updates
FROM amazon_products
ORDER BY bsr_updates DESC
LIMIT 20;

-- Today's inserts
SELECT COUNT(*) 
FROM amazon_products 
WHERE first_seen_at >= CURRENT_DATE;

-- Today's updates
SELECT COUNT(*) 
FROM amazon_products 
WHERE last_updated_at >= CURRENT_DATE 
  AND first_seen_at < CURRENT_DATE;
```

## 🐛 Troubleshooting

### Issue: No products scraped

**Cause**: ASINs don't have BSR  
**Solution**: BSR is REQUIRED - products without BSR are skipped

### Issue: Database connection error

**Cause**: Wrong credentials in `.env`  
**Solution**: Check DB_HOST, DB_PORT, DB_USER, DB_PASSWORD

### Issue: Apify API errors

**Cause**: Invalid APIFY_TOKEN or rate limit hit  
**Solution**: 
- Check token: `YOUR_APIFY_TOKEN`
- Increase rate limit delays

### Issue: Duplicate ASINs

**Cause**: Multiple keywords find same product  
**Solution**: Handled automatically (PRIMARY KEY + UPDATE)

## 📚 Files

```
flows/christmas/
├── complete_variant_01_mens_christmas.py  (COMPLETE workflow)
├── complete_variant_02_womens_holiday.py
├── complete_variant_03_funny_christmas.py
├── complete_variant_04_ugly_sweater.py
├── complete_variant_05_santa_claus.py
├── complete_variant_06_kids_christmas.py
├── complete_variant_07_couples_christmas.py
├── complete_variant_08_graphic_tees.py
├── complete_variant_09_holiday_polo.py
├── complete_variant_10_long_sleeve.py
├── schema.sql                             (Database schema)
├── .env                                   (Configuration)
└── README.md                              (This file)
```

## 🎯 Goal: 1000+ New Products

To achieve 1000+ products in database:
- **Run 2 variants** for 24 hours
- Each variant scrapes ~5,000 new/day
- Total: ~10,000 products in 24h
- Or run **5 variants** for 8 hours each

## 📞 Support

Issues? Check:
1. `.env` configuration
2. Database schema created
3. APIFY_TOKEN valid
4. Network connectivity
5. Prefect deployment (if using Prefect)

## 🔗 API Documentation

- [Amazon Search Autocomplete](https://apify.com/pintostudio/amazon-search-autocomplete-scraper)
- [Amazon Search Scraper](https://apify.com/axesso_data/amazon-search-scraper)
- [Amazon Products Scraper](https://apify.com/curious_coder/amazon-scraper)
