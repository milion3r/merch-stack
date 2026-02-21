# Prefect Workflows Reference

Complete reference for all Prefect flows, deployments, and supporting modules in the Prefect AI Stack.

---

## 1. Niche Search Flow

**File**: `flows/niche_search_flow.py`
**Deployment**: `cloud-niche-search`
**Trigger**: Cron every hour at `:15`
**Timeout**: 1 hour

### Purpose

Searches Amazon for products matching keywords in the queue. Fetches product data via the RapidAPI Amazon Data Scraper API and stores results for downstream enrichment.

### Data Sources

- **RapidAPI Amazon Data Scraper API** — product search, BSR retrieval

### Key Features

- **3-layer t-shirt keyword filtering**:
  1. **Blocklist** — rejects keywords containing blocked terms
  2. **Query suffix** — appends t-shirt-specific modifiers to search queries
  3. **Category filter** — ensures results belong to the correct Amazon category
- **BSR requirement** — products without a Best Sellers Rank are discarded (not saved)
- **Keyword locking** — prevents duplicate processing across runners:
  - Cloud runner processes keywords **Z→A** (reverse alphabetical)
  - Local runner processes keywords **A→Z** (standard alphabetical)
- Processes only keywords from `keyword_queue` with `status='approved'`

### Data Flow

```
keyword_queue (status='approved')
    │
    ▼
niche_search_flow
    │  → RapidAPI Amazon Data Scraper
    ▼
keyword_research_stats + keyword_research_products
```

### Tables

| Table | Role |
|-------|------|
| `keyword_queue` | Input — keywords to search (status='approved') |
| `keyword_research_stats` | Output — keyword-level aggregations |
| `keyword_research_products` | Output — raw Amazon product data |

---

## 2. MD Enrichment Flow

**File**: `flows/md_enrichment_flow.py`
**Deployment**: `cloud-enrichment`
**Trigger**: Cron every 2 hours at `:00`
**Timeout**: 2 hours

### Purpose

Enriches raw products with detailed pricing, BSR history, and sales estimates from external scraping services.

### Data Sources

- **Oxylabs** (primary) — web scraping for product details
- **MerchDominator** (disabled/toggle) — alternative enrichment source

### Key Features

- **Conditional source selection** via `workflow_settings`:
  - `enrichment_oxylabs_enabled` — toggles Oxylabs enrichment
  - `enrichment_md_enabled` — toggles MerchDominator enrichment
- **Reverse keyword ordering** — cloud processes Z→A to avoid collision with local A→Z
- **Lock-based anti-duplicate mechanism** using `keyword_enrichment_locks` table:
  - Locks acquired before processing a keyword
  - Prevents two runners from enriching the same keyword simultaneously
- **CockroachDB safety**: `SET lock_timeout = '3s'` for `ALTER TABLE` operations

### Data Flow

```
keyword_research_products
    │
    ▼
md_enrichment_flow
    │  → Oxylabs / MerchDominator
    ▼
keyword_products_enriched
```

### Tables

| Table | Role |
|-------|------|
| `keyword_research_products` | Input — raw products to enrich |
| `keyword_products_enriched` | Output — enriched product data |
| `keyword_enrichment_locks` | Locking — anti-duplicate processing |

### Configuration

```python
# workflow_settings keys
enrichment_md_enabled = True / False      # Toggle MerchDominator source
enrichment_oxylabs_enabled = True / False  # Toggle Oxylabs source
```

---

## 3. Competition Analyzer

**File**: `flows/niche_competition_flow.py`
**Deployment**: `cloud-competition`
**Trigger**: Cron every 30 minutes at `:05` and `:35`
**Timeout**: 45 minutes

### Purpose

AI-powered analysis of competition for each keyword. Classifies products by match quality and detects seller types.

### Key Features

- **AI keyword extraction** — uses `marvin` to extract keywords from product titles
- **Match classification**:
  - `exact` — title closely matches the search keyword
  - `partial` — title partially matches
  - `unrelated` — product is not relevant to the keyword
- **Seller type detection**:
  - **FBA** — Fulfilled by Amazon (third-party sellers)
  - **Merch by Amazon** — print-on-demand sellers (direct competitors)
- **Competition score calculation** — aggregated metric combining match quality, seller mix, and BSR distribution

### Data Flow

```
keyword_products_enriched
    │
    ▼
niche_competition_flow
    │  → AI (marvin) keyword extraction
    │  → Match classification
    │  → Seller type detection
    ▼
competition_analysis (scores per keyword)
```

---

## 4. Zombie Watchdog

**File**: `flows/zombie_watchdog_flow.py`
**Trigger**: Cron every 5 minutes
**Timeout**: N/A (lightweight)

### Purpose

Automatically cancels stuck or zombie flow runs that exceed their expected execution time.

### Key Features

- **Per-flow timeout thresholds** — each flow type has its own maximum allowed run time
- **Concurrency slot recovery** — frees up slots blocked by zombie runs
- **Logging** — records all cancelled runs for debugging

### Example Thresholds

| Flow | Max Run Time |
|------|-------------|
| `niche_search_flow` | 1 hour |
| `md_enrichment_flow` | 2 hours |
| `niche_competition_flow` | 45 minutes |
| `bananaflow_executor` | 10 minutes |

---

## 5. BananaFlow Executor

**File**: `flows/bananaflow/executor.py`
**Deployment**: `cloud-bananaflow`
**Trigger**: On-demand via BananaFlow API
**Timeout**: 10 minutes

### Purpose

Executes visual BananaFlow workflows (designed in the React UI) as Prefect flows. Processes workflow nodes in dependency order using topological sorting.

### Input Parameters

| Parameter | Type | Description |
|-----------|------|-------------|
| `workflow_json` | `string` | JSON-encoded workflow graph (nodes + edges) |
| `workflow_name` | `string` | Human-readable workflow name |

### Key Features

- **Kahn's topological sort** — determines correct execution order based on node dependencies
- **7 node types supported** — handles different processing operations within a workflow
- **Gemini API integration** — supports 4 AI task types for text processing
- **Prefect artifacts** — creates artifacts with execution results for each run
- **10-minute timeout** — prevents runaway workflows from consuming resources

### Execution Flow

```
workflow_json (from API)
    │
    ▼
Parse nodes + edges
    │
    ▼
Kahn's topological sort
    │  → Determine execution order
    ▼
Execute nodes sequentially
    │  → Gemini API calls (per node)
    ▼
Create Prefect artifacts with results
```

### Gemini API Task Types

The executor supports 4 task types when calling the Gemini API:

1. **Generate** — create new text content
2. **Summarize** — condense input text
3. **Classify** — categorize input into labels
4. **Extract** — pull structured data from text

---

## 6. Workflow Settings

**File**: `flows/workflow_settings.py`
**Type**: Module (not a Prefect flow)

### Purpose

Runtime settings module that reads configuration from the `workflow_settings` table in CockroachDB. Provides dynamic feature flags and tuning parameters for all flows.

### Key Settings

| Key | Type | Description |
|-----|------|-------------|
| `enrichment_md_enabled` | `bool` | Enable/disable MerchDominator enrichment |
| `enrichment_oxylabs_enabled` | `bool` | Enable/disable Oxylabs enrichment |
| `niche_search_batch_size` | `int` | Number of keywords to process per niche search run |

### Usage

```python
from flows.workflow_settings import get_setting

# Read a setting with default fallback
batch_size = get_setting("niche_search_batch_size", default=10)
oxylabs_enabled = get_setting("enrichment_oxylabs_enabled", default=True)
```

### Table Schema

```sql
CREATE TABLE workflow_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
```

---

## Cloud Runner Configuration

**File**: `flows/cloud_runner_docker.py`
**Type**: Entry point (Docker container main process)

### Purpose

Single entry point for all cloud-deployed flows. Runs inside GCP Cloud Run and serves flow deployments to Prefect Cloud.

### Key Features

- **`prefect.serve()`** with `limit=1` — ensures sequential execution (one flow at a time)
- **HTTP health check server** — responds to Cloud Run health probes to prevent container termination
- **Auto-downloads CockroachDB CA cert** on startup — required for secure database connections
- **Memory optimized** — ~250MB at runtime

### Startup Sequence

```
Container starts
    │
    ▼
Download CockroachDB CA certificate
    │
    ▼
Start HTTP health check server (background thread)
    │
    ▼
prefect.serve(
    enrichment_flow.to_deployment("cloud-enrichment", cron="0 */2 * * *"),
    niche_search_flow.to_deployment("cloud-niche-search", cron="15 * * * *"),
    competition_flow.to_deployment("cloud-competition", cron="5,35 * * * *"),
    bananaflow_executor.to_deployment("cloud-bananaflow"),
    limit=1
)
```

### Environment Variables

| Variable | Purpose |
|----------|---------|
| `PREFECT_API_KEY` | Prefect Cloud authentication |
| `PREFECT_API_URL` | Prefect Cloud workspace URL |
| `DATABASE_URL` | CockroachDB connection string |
| `RAPIDAPI_KEY` | RapidAPI authentication |
| `OXYLABS_USERNAME` | Oxylabs proxy credentials |
| `OXYLABS_PASSWORD` | Oxylabs proxy credentials |
| `GEMINI_API_KEY` | Google Gemini API key |

---

## Deployment Schedule Summary

| Deployment | Cron Expression | Schedule | Timeout |
|------------|----------------|----------|---------|
| `cloud-niche-search` | `15 * * * *` | Every hour at :15 | 1 hour |
| `cloud-enrichment` | `0 */2 * * *` | Every 2 hours at :00 | 2 hours |
| `cloud-competition` | `5,35 * * * *` | Every 30 min at :05, :35 | 45 min |
| `cloud-bananaflow` | — (on-demand) | Triggered via API | 10 min |
| Zombie Watchdog | `*/5 * * * *` | Every 5 minutes | — |

---

## Concurrency & Execution Model

- **Cloud Runner** uses `limit=1` — only one flow runs at a time
- **Zombie Watchdog** runs independently to recover stuck slots
- **Keyword locking** (Z→A vs A→Z) prevents cloud/local collisions
- **Lock timeout** (`3s`) prevents deadlocks on schema operations
- Flows are designed to be **idempotent** — safe to re-run without side effects
