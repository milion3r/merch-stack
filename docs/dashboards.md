# Dashboards Documentation

Two Flask-based monitoring dashboards provide visibility into keyword research and product enrichment workflows. Both connect to the shared CockroachDB instance and are deployed on Fly.io.

---

## 1. Keyword Research Dashboard

- **URL**: https://merch-keyword-dashboard.fly.dev
- **Framework**: Flask (Python)
- **Database**: CockroachDB (same instance as Prefect flows)
- **Purpose**: Monitor keyword research progress, manage the keyword queue, and view scraped products

### Pages & API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Main dashboard — HTML overview with stats and navigation |
| `/api/keywords` | GET | List researched keywords with product counts and stats |
| `/api/products` | GET | Products filtered by keyword, sort_type, with pagination |
| `/api/stats` | GET | Research progress stats (cached 60s for performance) |
| `/api/queue/list` | GET | Queue items with status filters (pending, approved, rejected) |
| `/api/queue/approve` | POST | Approve keywords for research |
| `/api/queue/reject` | POST | Reject keywords from the queue |
| `/api/queue/add` | POST | Add new keywords to the queue |
| `/api/queue/priority` | POST | Set keyword priority level |
| `/api/settings` | GET/POST | View or update workflow settings |
| `/api/profiles` | GET/POST/PUT/DELETE | CRUD for research profiles |
| `/api/tiers` | GET/POST/PUT/DELETE | CRUD for keyword tiers |
| `/api/copilot-niches` | GET | Copilot-discovered niches (20 niches across 4 tiers) |

### Special Feature: Copilot Niches

The dashboard includes an AI-powered niche discovery section:

- **20 verified niches** from AI research, organized across **4 tiers** (by competition/opportunity level)
- **"Dodaj GO nisze do keyword_queue"** button — batch-adds all approved niches to the keyword queue in one click
- **Modal view** with tier filters and verdict display (GO / WAIT / SKIP)
- Niches are pre-analyzed with competition scores, BSR ranges, and estimated demand

### Query Parameters

| Endpoint | Parameter | Description |
|----------|-----------|-------------|
| `/api/keywords` | `page`, `per_page` | Pagination (default: page 1, 50 per page) |
| `/api/products` | `keyword` | Filter by keyword |
| `/api/products` | `sort_type` | Sort order (e.g., `bsr_asc`, `price_desc`) |
| `/api/products` | `page`, `per_page` | Pagination |
| `/api/queue/list` | `status` | Filter by status: `pending`, `approved`, `rejected`, `researched` |
| `/api/copilot-niches` | `tier` | Filter by tier (1–4) |

---

## 2. Enrichment Monitor Dashboard

- **URL**: https://merch-enrichment-dashboard.fly.dev
- **Framework**: Flask (Python)
- **Database**: CockroachDB
- **Purpose**: Monitor product enrichment progress, BSR/price analysis, pipeline health

### Pages & API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Main dashboard — HTML overview with enrichment stats |
| `/api/stats` | GET | Enrichment stats (cached 60s for performance) |
| `/api/products` | GET | Enriched products with multi-keyword filter, text search, source filter |
| `/api/keywords` | GET | Keywords with enrichment status and progress |
| `/api/queue/list` | GET | Queue items for enrichment pipeline |
| `/api/queue/priority` | POST | Set focus tags for prioritized enrichment |
| `/api/settings` | GET/POST | Workflow settings (toggle MD/Oxylabs data source) |
| `/api/settings/test-dry` | POST | Dry-run test of the enrichment pipeline (no data written) |
| `/api/settings/test-live` | POST | Live test with actual data (writes results to DB) |

### Query Parameters

| Endpoint | Parameter | Description |
|----------|-----------|-------------|
| `/api/products` | `keywords` | Comma-separated keyword filter (multi-keyword support) |
| `/api/products` | `search` | Free-text search across product fields |
| `/api/products` | `source` | Filter by data source (e.g., `md`, `oxylabs`) |
| `/api/products` | `page`, `per_page` | Pagination |
| `/api/keywords` | `status` | Filter by enrichment status |

---

## Data Sources & Access Patterns

Both dashboards connect to the **same CockroachDB instance** used by Prefect flows.

| Access Type | Scope | Description |
|-------------|-------|-------------|
| **READ** | Product data | Dashboards only read product, keyword, and enrichment data |
| **WRITE** | `workflow_settings` | Dashboard settings (toggle sources, processing order) |
| **WRITE** | `keyword_queue` | Queue management (approve, reject, add, prioritize) |

> **Important:** Dashboards are **read-only for product data**. All product writes happen through Prefect flows in the Cloud Runner.

---

## Configuration

Both dashboards use these environment variables, set as Fly.io secrets:

| Variable | Description |
|----------|-------------|
| `DB_HOST` | CockroachDB hostname |
| `DB_PORT` | CockroachDB port (default: `26257`) |
| `DB_NAME` | Database name (default: `defaultdb`) |
| `DB_USER` | Database user |
| `DB_PASSWORD` | Database password |
| `PORT` | HTTP port — automatically set by Fly.io |

### Setting Secrets

```bash
flyctl secrets set \
  DB_HOST=your-cockroachdb-host \
  DB_PORT=26257 \
  DB_NAME=defaultdb \
  DB_USER=your_user \
  DB_PASSWORD=your_password \
  --app merch-keyword-dashboard
```

---

## Deployment

Both dashboards are deployed on **Fly.io free tier**.

| Property | Value |
|----------|-------|
| **Region** | `arn` (Stockholm) |
| **CPU** | Shared |
| **RAM** | 256MB |
| **Idle behavior** | Auto-stop on idle, auto-start on request |
| **HTTPS** | Enforced (Fly.io handles TLS termination) |

### Deploy Commands

```bash
# Keyword Research Dashboard
cd keyword-research-dashboard
flyctl deploy

# Enrichment Monitor Dashboard
cd md-enrichment-dashboard
flyctl deploy
```

### First-Time Setup

```bash
# Initialize the Fly app (one-time per dashboard)
flyctl launch --name merch-keyword-dashboard --region arn
flyctl launch --name merch-enrichment-dashboard --region arn
```

### Verify Deployment

```bash
# Check app status
flyctl status --app merch-keyword-dashboard
flyctl status --app merch-enrichment-dashboard

# View logs
flyctl logs --app merch-keyword-dashboard
flyctl logs --app merch-enrichment-dashboard

# Open in browser
flyctl open --app merch-keyword-dashboard
```
