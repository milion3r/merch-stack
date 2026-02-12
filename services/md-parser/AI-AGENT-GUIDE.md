# AI Agent Guide - Parser Service Usage

## 📋 Quick Reference for AI Models

This guide is for AI assistants (Claude, ChatGPT, Copilot) to understand how to use the Parser Service.

---

## 🎯 What is Parser Service?

**Purpose**: Parse Amazon HTML files and save products to Supabase database.

**Key Features:**
- ✅ Extracts product data (ASIN, title, price, BSR, etc.)
- ✅ Handles large HTML files (auto-chunking)
- ✅ Filters duplicates (updates only price & BSR)
- ✅ Saves to Supabase (amazon_products table)

---

## 🚀 Common User Requests

### Request 1: "Parse this HTML file"

**User says:** "Parse Best Sellers.html"

**What to do:**
```bash
cd /root/final-ai-stack/scraperstack/scrapegraph-ecosystem/scrapecraft/parser-service
python simple_parser.py "../archived-docs/agent-backups/Best Sellers.html"
```

**Expected output:**
```
✅ Found 50 products
✅ Saved to Supabase
✅ Duplicates filtered: 0
✅ New products: 50
```

### Request 2: "Check if products were saved to database"

**User says:** "Did products get saved to Supabase?"

**What to do:**
```bash
# Use Supabase MCP or direct query
python -c "
from supabase_client import get_supabase_client
client = get_supabase_client()
result = client.table('amazon_products').select('count').execute()
print(f'Total products in DB: {result.count}')
"
```

### Request 3: "Parse multiple HTML files"

**User says:** "Parse all HTML files in this folder"

**What to do:**
```bash
cd parser-service
for file in ../archived-docs/agent-backups/*.html; do
  echo "Parsing: $file"
  python simple_parser.py "$file"
done
```

### Request 4: "Test duplicate filtering"

**User says:** "Parse same file twice to test duplicates"

**What to do:**
```bash
# First run
python simple_parser.py "../archived-docs/agent-backups/Best Sellers.html"
# Output: 50 new products

# Second run (same file)
python simple_parser.py "../archived-docs/agent-backups/Best Sellers.html"
# Output: 0 new products, 50 updated (price/BSR only)
```

---

## 🔧 Configuration

### Environment Variables

**Required in `.env`:**
```bash
SUPABASE_URL=https://mlqltnfqzjovjwpvjpbi.supabase.co
SUPABASE_ANON_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
SUPABASE_SERVICE_ROLE_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
```

**Check if configured:**
```bash
cat parser-service/.env | grep SUPABASE_URL
```

### Database Schema

**Table:** `amazon_products`

**Columns:**
- `asin` (VARCHAR, UNIQUE) - Product identifier
- `title` (TEXT) - Product title
- `price` (NUMERIC) - Current price
- `bsr` (INTEGER) - Best Seller Rank
- `brand`, `category`, `image_url`, `product_url`, `rating`, `reviews_count`
- `created_at`, `updated_at` (TIMESTAMP)

**Upsert Logic:**
- ON CONFLICT (asin) DO UPDATE SET price, bsr, updated_at
- Prevents duplicates while keeping data fresh

---

## 📊 File Structure

```
parser-service/
├── simple_parser.py         # Main parser (use this!)
├── parser_service.py        # API server (optional)
├── html_chunker.py          # For large HTML files
├── supabase_client.py       # Supabase connection
├── requirements.txt         # Python dependencies
├── .env                     # Supabase credentials
├── INSTALL.md              # Full installation guide
└── AI-AGENT-GUIDE.md       # This file
```

---

## 🎓 Decision Tree for AI Agents

```
User request about parsing?
│
├─ Yes → User provides HTML path?
│  │
│  ├─ Yes → Run: python simple_parser.py <path>
│  │
│  └─ No → Ask: "Please provide HTML file path"
│
├─ User asks about database?
│  │
│  └─ Query Supabase with MCP or direct client
│
├─ User wants to test duplicates?
│  │
│  └─ Parse same file twice, show count difference
│
└─ User asks "how to use"?
   │
   └─ Show: INSTALL.md or this guide
```

---

## ⚠️ Important Notes

### DO:
✅ Always use `simple_parser.py` (most reliable)
✅ Check if `.env` exists before parsing
✅ Use full paths or relative paths from parser-service/
✅ Verify Supabase connection before bulk operations
✅ Show count of new vs updated products

### DON'T:
❌ Don't create new tables (use existing `amazon_products`)
❌ Don't hardcode credentials (use `.env`)
❌ Don't parse node_modules/ HTML files (test fixtures)
❌ Don't modify parser logic without understanding upsert

---

## 🧪 Testing Commands

### 1. Test Parser Installation
```bash
cd parser-service
python -c "import simple_parser; print('✅ Parser OK')"
```

### 2. Test Supabase Connection
```bash
python -c "from supabase_client import get_supabase_client; client = get_supabase_client(); print('✅ Supabase OK')"
```

### 3. Test Full Workflow
```bash
python simple_parser.py "../archived-docs/agent-backups/Best Sellers.html"
# Should output: ✅ Saved X products
```

### 4. Test Duplicate Filtering
```bash
python test_duplicate_logic.py
# Should show: Run 1 = N new, Run 2 = 0 new
```

---

## 📝 Sample Interaction

**User:** "Parse Best Sellers HTML and show me results"

**AI Agent Response:**
```bash
# 1. Parse HTML
cd /root/final-ai-stack/scraperstack/scrapegraph-ecosystem/scrapecraft/parser-service
python simple_parser.py "../archived-docs/agent-backups/Best Sellers.html"

# 2. Check results in database
python -c "
from supabase_client import get_supabase_client
client = get_supabase_client()
result = client.table('amazon_products').select('*').limit(10).execute()
print(f'Sample products: {result.data}')
"
```

**Expected Output:**
```
✅ Parsed 50 products
✅ New products: 50
✅ Duplicates: 0
✅ Sample: [{'asin': 'B08...', 'title': '...', 'price': 19.99}]
```

---

## 🚨 Error Handling

### Error: "No products found"
**Cause:** HTML structure unexpected
**Fix:** Check if HTML is Amazon product listing page

### Error: "Supabase connection failed"
**Cause:** Missing/invalid credentials
**Fix:** Check `.env` file exists and has correct keys

### Error: "Duplicate key violation"
**Cause:** UPSERT logic not working
**Fix:** Ensure table has UNIQUE constraint on `asin`

---

## 📚 Related Files

- **Full Install Guide**: `INSTALL.md`
- **API Documentation**: `README.md`
- **Table Setup**: `SUPABASE-TABLE-SETUP.md`
- **Implementation Status**: `IMPLEMENTATION-STATUS.md`

---

**Last Updated**: 2025-01-14  
**For**: AI Assistants (Claude, ChatGPT, Copilot)  
**Status**: ✅ Ready to Use
