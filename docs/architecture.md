# System Architecture & Data Flow

## High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     USER INTERFACES                              │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │  Keyword      │  │  Enrichment  │  │  BananaFlow UI       │  │
│  │  Dashboard    │  │  Dashboard   │  │  (Visual Editor)     │  │
│  │  Flask/Fly.io │  │  Flask/Fly.io│  │  React/GCP Cloud Run │  │
│  └──────┬───────┘  └──────┬───────┘  └──────────┬───────────┘  │
│         │                 │                      │               │
├─────────┼─────────────────┼──────────────────────┼───────────────┤
│         │     ORCHESTRATION LAYER                │               │
│         │                 │           ┌──────────┴──────────┐   │
│         │                 │           │  BananaFlow API      │   │
│         │                 │           │  FastAPI/Cloud Run   │   │
│         │                 │           └──────────┬──────────┘   │
│         │                 │                      │               │
│  ┌──────┴─────────────────┴──────────────────────┴──────────┐   │
│  │              Prefect Cloud (Orchestration)                │   │
│  │  Deployments: cloud-enrichment, cloud-niche-search,      │   │
│  │               cloud-competition, cloud-bananaflow         │   │
│  └──────────────────────┬───────────────────────────────────┘   │
│                         │                                        │
│  ┌──────────────────────┴───────────────────────────────────┐   │
│  │           Cloud Runner (GCP Cloud Run)                    │   │
│  │  flows/cloud_runner_docker.py — serve() with limit=1     │   │
│  │  ┌──────────┐ ┌─────────┐ ┌─────────┐ ┌──────────────┐  │   │
│  │  │Enrichment│ │Niche    │ │Competi- │ │BananaFlow    │  │   │
│  │  │Flow      │ │Search   │ │tion     │ │Executor      │  │   │
│  │  └──────────┘ └─────────┘ └─────────┘ └──────────────┘  │   │
│  └──────────────────────┬───────────────────────────────────┘   │
│                         │                                        │
├─────────────────────────┼────────────────────────────────────────┤
│                   DATA LAYER                                     │
│  ┌──────────────────────┴───────────────────────────────────┐   │
│  │              CockroachDB Serverless                       │   │
│  │  Tables: keyword_research_stats, keyword_research_products│   │
│  │          keyword_products_enriched, keyword_queue,        │   │
│  │          keyword_enrichment_locks, workflow_settings, ... │   │
│  └──────────────────────────────────────────────────────────┘   │
│                                                                  │
│  ┌────────────────┐  ┌────────────────┐  ┌──────────────────┐   │
│  │  RapidAPI      │  │  Oxylabs       │  │  Google Gemini   │   │
│  │  (Amazon Data) │  │  (Web Scraper) │  │  (AI Models)     │   │
│  └────────────────┘  └────────────────┘  └──────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

## Data Flow Pipelines

### 1. Niche Research Pipeline

```
keyword_queue (status='approved')
    │
    ▼
niche_search_flow
    │  ← RapidAPI Amazon Data Scraper
    ▼
keyword_research_stats + keyword_research_products
    │
    ▼
md_enrichment_flow
    │  ← Oxylabs / MerchDominator
    ▼
keyword_products_enriched
    │
    ▼
niche_competition_flow
    │  ← AI (marvin) keyword extraction
    ▼
competition_analysis (scores, match classification)
```

**Flow**: `keyword_queue` → `niche_search_flow` → `keyword_research_products` → `md_enrichment_flow` → `keyword_products_enriched` → `niche_competition_flow` → competition analysis results.

### 2. BananaFlow Pipeline

```
BananaFlow UI (React)
    │
    ▼
BananaFlow API (FastAPI)
    │  workflow_json + workflow_name
    ▼
Prefect Cloud (cloud-bananaflow deployment)
    │
    ▼
BananaFlow Executor
    │  Kahn's topological sort → ordered node execution
    ▼
Gemini API (per-node processing)
    │
    ▼
Results (Prefect artifacts)
```

**Flow**: UI → API → Prefect → executor (topological sort) → Gemini API → results stored as Prefect artifacts.

## Database Schema

### Key Tables

| Table | Purpose | Key Columns |
|-------|---------|-------------|
| `keyword_research_stats` | Keyword-level aggregations | keyword, total_products, avg_bsr, search_volume |
| `keyword_research_products` | Raw Amazon products from niche search | asin, title, bsr, price, keyword_id |
| `keyword_products_enriched` | Products enriched with BSR/pricing data | asin, enriched_bsr, sales_estimate, price_history |
| `keyword_queue` | Research pipeline queue | keyword, status (approved/processing/done), priority |
| `keyword_enrichment_locks` | Anti-duplicate locking for enrichment | keyword, locked_by, locked_at, expires_at |
| `workflow_settings` | Runtime configuration for all flows | key, value, description |

### Entity Relationships

```
keyword_queue (1) ──→ (N) keyword_research_stats
keyword_research_stats (1) ──→ (N) keyword_research_products
keyword_research_products (1) ──→ (1) keyword_products_enriched
keyword_queue (1) ──→ (1) keyword_enrichment_locks
```

### Locking Strategy

The system uses a **lock-based anti-duplicate mechanism** to prevent cloud and local runners from processing the same keyword simultaneously:

- **Cloud runner**: processes keywords Z→A (reverse alphabetical)
- **Local runner**: processes keywords A→Z (standard alphabetical)
- **Lock table**: `keyword_enrichment_locks` tracks which keyword is being processed and by whom
- **Lock timeout**: `SET lock_timeout = '3s'` for `ALTER TABLE` safety in CockroachDB

## Deployment Map

| Service | Platform | Region | Resources | Estimated Cost |
|---------|----------|--------|-----------|----------------|
| Cloud Runner | GCP Cloud Run | us-central1 | 1 vCPU, 512Mi | ~$15/mo (free credits) |
| BananaFlow UI | GCP Cloud Run | us-central1 | 1 CPU, 128Mi | ~$0 (scale to 0) |
| BananaFlow API | GCP Cloud Run | us-central1 | 1 CPU, 256Mi | ~$0 (scale to 0) |
| Keyword Dashboard | Fly.io | arn (Stockholm) | shared CPU, 256MB | Free tier |
| Enrichment Dashboard | Fly.io | arn (Stockholm) | shared CPU, 256MB | Free tier |
| Database | CockroachDB | auto | 5GB storage | Free tier |
| Orchestration | Prefect Cloud | — | Hobby plan | Free |

### Infrastructure Notes

- **GCP Cloud Run** services scale to zero when idle, keeping costs minimal.
- **Fly.io** dashboards run on the free tier with shared CPU in the Stockholm region.
- **CockroachDB Serverless** provides automatic scaling with a 5GB free storage tier.
- **Prefect Cloud** Hobby plan handles orchestration at no cost.
- **Total estimated cost**: ~$15/month (primarily Cloud Runner compute), offset by GCP free credits.

## External API Dependencies

| API | Provider | Purpose | Used By |
|-----|----------|---------|---------|
| Amazon Data Scraper | RapidAPI | Product search, BSR data | `niche_search_flow` |
| Oxylabs Web Scraper | Oxylabs | Product detail enrichment | `md_enrichment_flow` |
| MerchDominator | MerchDominator | Product enrichment (toggle) | `md_enrichment_flow` |
| Google Gemini | Google AI | AI text processing (4 task types) | `bananaflow/executor` |
| Prefect Cloud API | Prefect | Flow orchestration, scheduling | `cloud_runner_docker` |
