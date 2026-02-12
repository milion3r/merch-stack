# Parser Service - AI-Powered HTML Parser with Chunking

## 🎯 Features

- **300MB+ HTML Support** - Handles massive files with intelligent chunking
- **Pattern Detection** - Auto-detects Amazon products, tables, articles
- **AI Parsing** - LLM-based extraction with DeepSeek/OpenRouter
- **Supabase Storage** - Automatic batch insert to Supabase
- **Parallel Processing** - Process 3 chunks simultaneously
- **RESTful API** - FastAPI endpoints for easy integration

## 🏗️ Architecture

```
HTML (300MB) → Chunker → [Chunk 1, Chunk 2, ...] → LLM Parser → Supabase
                ↓                                        ↓
           Pattern Detection                    Parallel Processing
           (Amazon, Tables, etc.)              (3 chunks at once)
```

## 📦 Installation

```bash
cd parser-service

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your credentials
```

## 🚀 Quick Start

### 1. Start API Server

```bash
source venv/bin/activate
python api.py
```

Server starts on http://localhost:8030

### 2. Parse HTML File

```bash
curl -X POST http://localhost:8030/parse \
  -F "file=@bestsellers.html" \
  -F "prompt=Extract products with title, price, rating" \
  -F "table_name=amazon_products"
```

### 3. Parse HTML Text

```bash
curl -X POST http://localhost:8030/parse \
  -F "html=<div class='product'>...</div>" \
  -F "prompt=Extract title and price" \
  -F "table_name=products"
```

## 🔧 CLI Usage

```bash
# Parse with natural language prompt
python parser_service.py bestsellers.html amazon_products "Extract title, price, rating"

# Test chunker
python html_chunker.py bestsellers.html

# Test LLM parser
python llm_parser.py
```

## 📊 Chunking Strategy

### Pattern-Based (Best for Listings)

Automatically detects:
- Amazon products (`div[data-asin]`, `.s-result-item`)
- Tables (`tr` rows)
- Articles (`article`, `.post`)
- Search results (`.result`)

**Benefits:**
- Chunks by logical boundaries (complete products)
- Preserves parent context (header, nav)
- More accurate extraction

### Size-Based (Fallback)

For unstructured HTML:
- Splits at tag boundaries (doesn't break tags)
- 500KB chunks with 5KB overlap
- Tag-safe breakpoints

## 🎛️ Configuration

Edit `.env`:

```bash
# Supabase
SUPABASE_URL=https://xxx.supabase.co
SUPABASE_ANON_KEY=eyJ...

# OpenRouter
OPENAI_API_KEY=sk-or-v1-...
OPENAI_MODEL=deepseek/deepseek-chat-v3.1:free

# Parser
MAX_CHUNK_SIZE=500000     # 500KB per chunk
PARALLEL_CHUNKS=3         # Process 3 at once
PARSER_OVERLAP=5000       # 5KB overlap
```

## 📡 API Endpoints

### POST /parse

Parse HTML file or text.

**Form Data:**
- `file` (optional) - HTML file upload
- `html` (optional) - Raw HTML text
- `prompt` (required) - What to extract (natural language)
- `table_name` (required) - Supabase table name
- `url` (optional) - Source URL

**Response:**
```json
{
  "success": true,
  "result": {
    "status": "success",
    "file_size_mb": 3.8,
    "chunks_total": 1,
    "chunks_processed": 1,
    "items_extracted": 144,
    "items_saved": 144,
    "chunking_method": "Amazon product",
    "table_name": "amazon_products"
  }
}
```

### POST /parse-json

JSON alternative to /parse.

**Body:**
```json
{
  "html": "<div>...</div>",
  "prompt": "Extract products",
  "table_name": "products",
  "html_url": "https://example.com"
}
```

### GET /health

Health check.

### GET /stats

Service statistics.

## 🧪 Testing

```bash
# Test chunker
python html_chunker.py ../archived-docs/agent-backups/Best\ Sellers.html

# Test parser (requires Supabase credentials)
export SUPABASE_ANON_KEY=eyJ...
python parser_service.py bestsellers.html test_products "Extract title and price"

# Test API
source venv/bin/activate
python api.py &
curl http://localhost:8030/health
```

## 🔍 Example: Amazon Bestsellers

```bash
# Parse Amazon bestsellers page
python parser_service.py \
  ../archived-docs/agent-backups/Best\ Sellers.html \
  amazon_bestsellers \
  "Extract product title, price, rating, image URL, and ASIN"
```

**Result:**
- File: 4MB HTML
- Detected: 144 Amazon products
- Chunks: 1 (pattern-based)
- Extracted: 144 items
- Saved to: `amazon_bestsellers` table

## 📚 Integration with ScrapeCraft

### Option 1: Standalone Service (Recommended)

Add to docker-compose.yml:

```yaml
parser-service:
  build: ./parser-service
  ports:
    - "8030:8030"
  environment:
    - SUPABASE_URL=${SUPABASE_URL}
    - SUPABASE_ANON_KEY=${SUPABASE_ANON_KEY}
    - OPENAI_API_KEY=${OPENAI_API_KEY}
```

Call from ScrapeCraft agent:
```python
import httpx

async with httpx.AsyncClient() as client:
    response = await client.post(
        "http://parser-service:8030/parse",
        files={"file": html_content},
        data={
            "prompt": "Extract products",
            "table_name": "items"
        }
    )
```

### Option 2: Direct Integration

Add to ScrapeCraft backend:
```python
from parser_service import ParserService

parser = ParserService(...)
result = await parser.parse_file_simple(
    html_file=Path("data.html"),
    prompt="Extract items",
    table_name="scraped_data"
)
```

## 🐛 Troubleshooting

### "Failed to parse after 3 attempts"
- Check HTML structure (valid tags?)
- Simplify prompt
- Reduce MAX_CHUNK_SIZE

### "No pattern detected"
- Normal for generic HTML
- Falls back to size-based chunking
- Still works, just less optimized

### "Supabase insert failed"
- Verify table exists
- Check credentials
- Ensure schema matches extracted fields

## 📝 TODO

- [ ] Add Dockerfile
- [ ] Support more patterns (eBay, Etsy, etc.)
- [ ] Caching for repeated parses
- [ ] Webhook notifications
- [ ] Progress tracking for large files

## 📄 License

MIT
