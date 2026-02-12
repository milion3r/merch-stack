# Parser Service - Quick Start

**Parser is READY** on port **8092** 🎉

## Test Now

```bash
curl -X POST http://localhost:8092/parse \
  -F "file=@yourfile.html" \
  -F "prompt=Extract: title, price, rating" \
  -F "table_name=products"
```

## Config

- **URL**: http://localhost:8092
- **Model**: qwen/qwen3-coder:free (no privacy restrictions)
- **Supabase**: Configured ✅
- **Max File Size**: 300MB
- **Auto-chunking**: 500KB chunks

## Test Files

```bash
# Small (3.9MB) - Amazon bestsellers
/archived-docs/agent-backups/Best Sellers.html

# Large (47MB) - Merch archive
/archived-docs/agent-backups/Merch Archive.html

# Medium (36MB) - Seller trends
/archived-docs/agent-backups/Seller Trends.html
```

## Full Docs

See `/PARSER-INTEGRATION.md` for complete documentation.

---

**Status**: ✅ OPERATIONAL
**Last Test**: 2025-10-14 02:45 UTC
