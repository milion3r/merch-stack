# Parser Service - Supabase Table Setup

## ⚠️ Required: Create Table in Supabase

Parser Service wymaga tabeli w Supabase do zapisu wyników. Użyj jednego z poniższych SQL w **Supabase SQL Editor**.

---

## Option 1: Universal `parsed_products` Table (Recommended)

Uniwersalna tabela dla wszystkich źródeł (Amazon, Merch Archive, itp.):

```sql
-- Create universal parsed products table
CREATE TABLE IF NOT EXISTS public.parsed_products (
    id BIGSERIAL PRIMARY KEY,
    
    -- Product data (flexible JSONB)
    data JSONB NOT NULL,
    
    -- Metadata
    source TEXT,              -- 'amazon_bestsellers', 'merch_archive', etc.
    source_url TEXT,
    parser_version TEXT,
    _chunk_id INTEGER,
    _chunk_context JSONB,
    
    -- Timestamps
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_parsed_products_source ON public.parsed_products(source);
CREATE INDEX IF NOT EXISTS idx_parsed_products_created_at ON public.parsed_products(created_at);
CREATE INDEX IF NOT EXISTS idx_parsed_products_data_gin ON public.parsed_products USING GIN(data);

-- RLS (Row Level Security)
ALTER TABLE public.parsed_products ENABLE ROW LEVEL SECURITY;

-- Policies
CREATE POLICY "Enable read access for all users" ON public.parsed_products
    FOR SELECT USING (true);

CREATE POLICY "Enable insert for authenticated users only" ON public.parsed_products
    FOR INSERT WITH CHECK (true);

-- Grants
GRANT ALL ON public.parsed_products TO authenticated;
GRANT ALL ON public.parsed_products TO service_role;
GRANT USAGE, SELECT ON SEQUENCE parsed_products_id_seq TO authenticated;
GRANT USAGE, SELECT ON SEQUENCE parsed_products_id_seq TO service_role;

-- Example data structure:
-- {
--   "title": "Product Name",
--   "price": "$19.99",
--   "rating": 4.5,
--   "asin": "B0123456",
--   "image_url": "https://...",
--   "custom_field": "any value"
-- }
```

---

## Option 2: Specific `amazon_bestsellers` Table

Dedykowana tabela dla Amazon:

```sql
-- Create amazon_bestsellers table
CREATE TABLE IF NOT EXISTS public.amazon_bestsellers (
    id BIGSERIAL PRIMARY KEY,
    
    -- Product fields
    title TEXT,
    price TEXT,
    rating NUMERIC,
    asin TEXT,
    image_url TEXT,
    
    -- Metadata
    source_url TEXT,
    parser_version TEXT,
    _chunk_id INTEGER,
    _chunk_context JSONB,
    
    -- Timestamps
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_amazon_bestsellers_asin ON public.amazon_bestsellers(asin);
CREATE INDEX IF NOT EXISTS idx_amazon_bestsellers_created_at ON public.amazon_bestsellers(created_at);

-- RLS
ALTER TABLE public.amazon_bestsellers ENABLE ROW LEVEL SECURITY;

-- Policies
CREATE POLICY "Enable read access for all users" ON public.amazon_bestsellers
    FOR SELECT USING (true);

CREATE POLICY "Enable insert for authenticated users only" ON public.amazon_bestsellers
    FOR INSERT WITH CHECK (true);

-- Grants
GRANT ALL ON public.amazon_bestsellers TO authenticated;
GRANT ALL ON public.amazon_bestsellers TO service_role;
GRANT USAGE, SELECT ON SEQUENCE amazon_bestsellers_id_seq TO authenticated;
GRANT USAGE, SELECT ON SEQUENCE amazon_bestsellers_id_seq TO service_role;
```

---

## How to Apply

1. Go to Supabase Dashboard: https://mlqltnfqzjovjwpvjpbi.supabase.co/project/mlqltnfqzjovjwpvjpbi/sql
2. Click **"New query"**
3. Paste SQL above
4. Click **"Run"**
5. Verify in **Table Editor**: `parsed_products` or `amazon_bestsellers` should appear

---

## Usage in Parser

### Universal table (Option 1):
```python
result = await service.parse_file_simple(
    html_file=Path("bestsellers.html"),
    prompt="Extract products with title, price, rating",
    table_name="parsed_products",  # ← Universal table
    url="https://amazon.com/bestsellers"
)
```

Data stored as:
```json
{
  "data": {
    "title": "...",
    "price": "...",
    "rating": 4.5
  },
  "source": "parsed_products",
  "source_url": "https://..."
}
```

### Specific table (Option 2):
```python
result = await service.parse_file_simple(
    html_file=Path("bestsellers.html"),
    prompt="Extract products with title, price, rating, ASIN, image_url",
    table_name="amazon_bestsellers",  # ← Specific table
    url="https://amazon.com/bestsellers"
)
```

Data stored as flat structure:
```json
{
  "title": "...",
  "price": "...",
  "rating": 4.5,
  "asin": "...",
  "image_url": "..."
}
```

---

## 🎯 Recommendation

Use **Option 1** (`parsed_products`) for flexibility. Parser can extract different fields for different sources without schema changes.

---

## Troubleshooting

**Error**: `Could not find the table 'public.XXX' in the schema cache`
- Solution: Run SQL in Supabase SQL Editor (step 1-4 above)

**Error**: `permission denied for table XXX`
- Solution: Ensure `GRANT ALL` statements executed (included in SQL above)

**Error**: `insert or update on table violates row-level security policy`
- Solution: Use `SUPABASE_SERVICE_ROLE_KEY` in parser (not anon key)

---

## Test Connection

After creating table:

```bash
cd parser-service
source venv/bin/activate
export $(cat .env | grep -v '^#' | xargs)
python test_parser_direct.py
```

Expected output:
```
✅ Extracted 21 items
✅ Parse job complete: 21/21 items saved
```
