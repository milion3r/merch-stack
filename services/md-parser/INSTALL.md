# Parser Service - Installation & Usage Guide

## 📋 Overview

Parser Service to autonomiczny serwis do parsowania HTML-i Amazon (bestsellers, seller trends, merch archive) i zapisywania produktów do Supabase.

**Główne funkcje:**
- ✅ Parsowanie Amazon HTML (bestsellers, seller trends, merch archive)
- ✅ Automatyczne dzielenie dużych HTML-i (chunking)
- ✅ Inteligentne filtrowanie duplikatów (upsert based on ASIN)
- ✅ Zapisywanie do Supabase (tabela: amazon_products)
- ✅ Aktualizacja tylko cen i BSR dla istniejących produktów

---

## 🚀 Quick Start

### 1. Instalacja Dependencies

```bash
cd parser-service

# Python dependencies
pip install -r requirements.txt

# Node.js dependencies (optional, dla TypeScript parser)
npm install
```

### 2. Konfiguracja Supabase

**Environment Variables** (`.env`):

```bash
# Supabase Connection
SUPABASE_URL=https://mlqltnfqzjovjwpvjpbi.supabase.co
SUPABASE_ANON_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
SUPABASE_SERVICE_ROLE_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
SUPABASE_PROJECT_ID=mlqltnfqzjovjwpvjpbi

# Database Password
SUPABASE_DB_PASSWORD=Pala7474@@

# Access Token (optional)
SUPABASE_ACCESS_TOKEN=sbp_be5f41edd6ca3f95afd948e582f1f964d65a5d74
```

**Tworzenie Tabeli w Supabase** (jeśli nie istnieje):

```sql
CREATE TABLE amazon_products (
  id BIGSERIAL PRIMARY KEY,
  asin VARCHAR(20) UNIQUE NOT NULL,
  title TEXT,
  brand TEXT,
  price NUMERIC(10,2),
  bsr INTEGER,
  category TEXT,
  image_url TEXT,
  product_url TEXT,
  rating NUMERIC(3,2),
  reviews_count INTEGER,
  created_at TIMESTAMP DEFAULT NOW(),
  updated_at TIMESTAMP DEFAULT NOW()
);

-- Index dla szybkiego wyszukiwania
CREATE INDEX idx_amazon_products_asin ON amazon_products(asin);
CREATE INDEX idx_amazon_products_bsr ON amazon_products(bsr);
```

Lub użyj gotowego skryptu:
```bash
python create_table.py
```

---

## 📖 Usage

### Option 1: Simple Parser (Recommended)

**Direct Parsing:**

```bash
python simple_parser.py path/to/amazon.html
```

**Example:**

```bash
# Parse Best Sellers HTML
python simple_parser.py ../archived-docs/agent-backups/"Best Sellers.html"

# Parse Seller Trends HTML
python simple_parser.py ../archived-docs/agent-backups/mdparser/"4Seller Trends.html"

# Parse Merch Archive HTML
python simple_parser.py ../archived-docs/agent-backups/"Merch Archive.html"
```

**Output:**
- Produkty zapisane do Supabase
- Duplikaty automatycznie filtrowane (update only price & BSR)
- JSON output: `products.json`

### Option 2: Parser Service (API Server)

**Start Server:**

```bash
# Development
python parser_service.py

# Production (with Docker)
docker-compose up -d parser-service
```

**API Endpoint:**

```bash
# POST /parse
curl -X POST http://localhost:8030/parse \
  -H "Content-Type: application/json" \
  -d '{
    "html_content": "<html>...</html>",
    "source": "bestsellers"
  }'
```

**Response:**

```json
{
  "success": true,
  "products_count": 50,
  "duplicates_filtered": 12,
  "new_products": 38,
  "updated_products": 12
}
```

### Option 3: LLM Parser (Advanced)

**For complex/dynamic HTML:**

```bash
python llm_parser.py path/to/complex.html
```

*Note: Requires OpenAI API key (uses GPT-4 for extraction)*

---

## 🔧 Advanced Features

### HTML Chunking (Large Files)

**Automatic chunking** dla HTML &gt; 10MB:

```bash
# Chunk HTML first (optional, done automatically)
python html_chunker.py large_file.html --max-size 5MB

# Parse chunks (auto-chunking enabled)
python simple_parser.py large_file.html
```

**Manual chunking:**

```python
from html_chunker import HTMLChunker

chunker = HTMLChunker()
chunks = chunker.chunk_file("large.html", max_size_mb=5)

for chunk in chunks:
    # Parse each chunk
    parser.parse(chunk)
```

### Duplicate Filtering Logic

**How it works:**

1. **ASIN check**: Query Supabase for existing ASIN
2. **If exists**: UPDATE only `price`, `bsr`, `updated_at`
3. **If new**: INSERT all product data

**Example:**

```python
# First run: 50 products inserted
python simple_parser.py bestsellers.html
# Output: 50 new products

# Second run (same HTML): 0 inserts, 50 updates
python simple_parser.py bestsellers.html
# Output: 0 new products, 50 updated (price/BSR)
```

### Testing Duplicate Logic

**Test script:**

```bash
# Parse same file twice
python test_duplicate_logic.py

# Expected output:
# Run 1: 50 new products
# Run 2: 0 new products, 50 updates
```

---

## 📊 Data Schema

**amazon_products Table:**

| Field | Type | Description | Example |
|-------|------|-------------|---------|
| `id` | BIGSERIAL | Primary key | 1 |
| `asin` | VARCHAR(20) | Amazon ASIN (unique) | B08N5WRWNW |
| `title` | TEXT | Product title | "Funny T-Shirt" |
| `brand` | TEXT | Brand name | "Nike" |
| `price` | NUMERIC(10,2) | Current price | 19.99 |
| `bsr` | INTEGER | Best Seller Rank | 12345 |
| `category` | TEXT | Category | "Clothing" |
| `image_url` | TEXT | Image URL | https://... |
| `product_url` | TEXT | Product URL | https://amazon.com/dp/... |
| `rating` | NUMERIC(3,2) | Rating (1-5) | 4.5 |
| `reviews_count` | INTEGER | Number of reviews | 234 |
| `created_at` | TIMESTAMP | First insert | 2025-01-14 10:30:00 |
| `updated_at` | TIMESTAMP | Last update | 2025-01-14 12:45:00 |

**Constraints:**
- `asin` is UNIQUE (prevents duplicates)
- `price` and `bsr` are updated on duplicate ASIN

---

## 🐛 Troubleshooting

### 1. "No products found in HTML"

**Przyczyna:** HTML structure changed or wrong file

**Fix:**
- Sprawdź czy HTML zawiera Amazon product listings
- Użyj `llm_parser.py` dla niestandardowych HTML-i

### 2. "Supabase connection error"

**Przyczyna:** Błędne credentials lub brak dostępu

**Fix:**
```bash
# Test connection
python supabase_client.py

# Expected output: "✅ Supabase connection OK"
```

### 3. "Duplicate products inserted"

**Przyczyna:** Brak indexu na `asin` lub logic error

**Fix:**
```sql
-- Ensure UNIQUE constraint exists
ALTER TABLE amazon_products ADD CONSTRAINT amazon_products_asin_key UNIQUE (asin);
```

### 4. "HTML chunking fails"

**Przyczyna:** Invalid HTML or encoding issues

**Fix:**
```bash
# Check HTML encoding
file -i amazon.html

# Convert if needed
iconv -f ISO-8859-1 -t UTF-8 amazon.html > amazon_utf8.html
```

---

## 🧪 Testing

### Unit Tests

```bash
# Run all tests
pytest tests/

# Test specific module
pytest tests/test_parser.py

# Test duplicate filtering
python test_duplicate_filtering.py
```

### Integration Tests

```bash
# Test full workflow
./test.sh

# Expected output:
# ✅ HTML chunking OK
# ✅ Parsing OK
# ✅ Supabase insert OK
# ✅ Duplicate filtering OK
```

---

## 📦 Docker Deployment

**Dockerfile:**

```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "parser_service.py"]
```

**docker-compose.yml:**

```yaml
parser-service:
  build: ./parser-service
  ports:
    - "8030:8030"
  env_file:
    - ./parser-service/.env
  volumes:
    - ./parser-service:/app
  restart: unless-stopped
```

**Deploy:**

```bash
docker-compose up -d parser-service
```

---

## 📝 Best Practices

1. **Always use `.env`** for credentials (never hardcode)
2. **Test on small HTML** first (before processing 300MB files)
3. **Enable chunking** for HTML &gt; 10MB
4. **Monitor Supabase usage** (API limits, storage)
5. **Backup database** before bulk operations

---

## 🚀 Next Steps

1. **Schedule parsing** with Prefect workflows
2. **Add monitoring** (Prometheus, Grafana)
3. **Implement rate limiting** for API
4. **Add webhook notifications** on completion
5. **Create dashboard** for parsed data visualization

---

## 📚 Related Documentation

- **Parser Architecture**: `docs/PARSER-ARCHITECTURE.md`
- **API Reference**: `docs/API-REFERENCE.md`
- **Supabase Schema**: `SUPABASE-TABLE-SETUP.md`
- **Development Guide**: `README.md`

---

**Last Updated**: 2025-01-14  
**Version**: 1.0.0  
**Status**: ✅ Production Ready
