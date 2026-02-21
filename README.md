<div align="center">

# 🧞 Prefect AI Stack

### Amazon Merch Research & Automation Platform

[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://python.org)
[![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev)
[![Prefect 3.x](https://img.shields.io/badge/Prefect-3.x-024DFD?logo=prefect&logoColor=white)](https://prefect.io)
[![GCP Cloud Run](https://img.shields.io/badge/GCP-Cloud%20Run-4285F4?logo=googlecloud&logoColor=white)](https://cloud.google.com/run)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

End-to-end pipeline for Amazon Merch (Print-on-Demand) t-shirt niche research, product enrichment, competition analysis, and AI image generation via visual workflows.

</div>

---

## 📋 Table of Contents

- [Architecture](#-architecture)
- [Components](#-components)
- [Cloud Infrastructure](#-cloud-infrastructure)
- [Tech Stack](#-tech-stack)
- [Quick Start](#-quick-start)
- [Project Structure](#-project-structure)
- [Environment Variables](#-environment-variables)
- [License](#-license)

---

## 🏗 Architecture

The platform is organized into three layers:

```
┌─────────────────────────────────────────────────────────┐
│              Visual Workflow Layer                       │
│   BananaFlow node editor → Prefect-executed pipelines   │
├─────────────────────────────────────────────────────────┤
│              Intelligence Layer                         │
│   AI competition analysis · Niche scoring               │
├─────────────────────────────────────────────────────────┤
│              Data Collection Layer                      │
│   RapidAPI + Oxylabs scrapers · BSR/pricing enrichment  │
└─────────────────────────────────────────────────────────┘
```

### 1️⃣ Data Collection Layer

Prefect workflows scrape Amazon via **RapidAPI** and **Oxylabs**, enrich products with BSR rankings, pricing data, and sales estimates.

### 2️⃣ Intelligence Layer

AI-powered competition analysis and niche scoring evaluate keyword viability, saturation, and revenue potential.

### 3️⃣ Visual Workflow Layer

**BananaFlow** — a visual node-based editor for building AI image generation workflows, executed as Prefect flows.

---

## 🧩 Components

### 🔄 Prefect Flows (`flows/scrapers/`)

| Flow | File | Purpose | Schedule |
|------|------|---------|----------|
| **Niche Search** | `niche_search_flow.py` | Searches Amazon for products by keyword, extracts BSR-qualified items | Every hour |
| **MD Enrichment** | `md_enrichment_flow.py` | Enriches products with detailed pricing, BSR history, sales estimates via Oxylabs | Every 2 hours |
| **Competition Analyzer** | `niche_competition_flow.py` | AI analysis of competition landscape per keyword | Every 30 min |
| **Zombie Watchdog** | `zombie_watchdog_flow.py` | Auto-cancels stuck/zombie flow runs | Every 5 min |

### 🍌 BananaFlow (`flows/bananaflow/`)

| Component | File | Purpose |
|-----------|------|---------|
| **Executor** | `executor.py` | Converts BananaFlow JSON → Prefect flow (topological sort, node dispatch) |
| **Gemini Tasks** | `gemini_tasks.py` | Prefect tasks wrapping Gemini API (text gen, image gen, image edit, preset exec) |
| **API** | `api.py` | FastAPI backend bridging BananaFlow UI → Prefect Cloud |

### 🎨 BananaFlow UI (`bananaflow-ui/`)

Visual node-based workflow editor built with **React 19 + TypeScript + Vite**.

- **7 node types**: `TEXT_INPUT` · `IMAGE_INPUT` · `TEXT_GENERATOR` · `IMAGE_EDITOR` · `VIDEO_GENERATOR` · `OUTPUT_DISPLAY` · `PROMPT_PRESET`
- **Execution modes**: "Run Local" (direct Gemini API) + "Run in Prefect" (via Prefect Cloud)
- **28 presets** for common image transformations

### 📊 Dashboards

| Dashboard | URL | Purpose |
|-----------|-----|---------|
| **Keyword Research** | `merch-keyword-dashboard.fly.dev` | Research progress, keyword queue, product stats |
| **Enrichment Monitor** | `merch-enrichment-dashboard.fly.dev` | Enriched product analysis, BSR/price trends |

---

## ☁️ Cloud Infrastructure

| Service | Platform | URL |
|---------|----------|-----|
| Prefect Cloud Runner | GCP Cloud Run | `prefect-cloud-runner-527764352084.us-central1.run.app` |
| BananaFlow UI | GCP Cloud Run | `bananaflow-ui-527764352084.us-central1.run.app` |
| BananaFlow API | GCP Cloud Run | `bananaflow-api-527764352084.us-central1.run.app` |
| Keyword Dashboard | Fly.io | `merch-keyword-dashboard.fly.dev` |
| Enrichment Dashboard | Fly.io | `merch-enrichment-dashboard.fly.dev` |
| Database | CockroachDB Serverless | `muted-owl-12761.jxf.cockroachlabs.cloud` |
| Orchestration | Prefect Cloud | `app.prefect.cloud` |

---

## 🛠 Tech Stack

| Category | Technologies |
|----------|-------------|
| **Backend** | Python 3.11, Prefect 3.x, FastAPI, Flask |
| **Frontend** | React 19, TypeScript 5.8, Vite 6.2, Tailwind CSS |
| **AI** | Google Gemini API (`gemini-2.5-flash`, `imagen-4.0`, `veo-2.0`) |
| **Database** | CockroachDB Serverless (PostgreSQL compatible) |
| **APIs** | RapidAPI (Amazon Data Scraper), Oxylabs |
| **Infrastructure** | GCP Cloud Run, Fly.io, Docker |

---

## 🚀 Quick Start

### Prerequisites

- Python 3.11+
- Node.js 20+
- Docker & Docker Compose
- A [Prefect Cloud](https://app.prefect.cloud) account

### 1. Clone the repository

```bash
git clone https://github.com/your-org/prefect-ai-stack.git
cd prefect-ai-stack
```

### 2. Configure environment variables

Copy the example env file and fill in your credentials:

```bash
cp .env.example .env
```

See [Environment Variables](#-environment-variables) for the full list of required variables.

### 3. Local development

```bash
docker-compose up
```

This starts the full local stack: Prefect worker, BananaFlow API, dashboards, and supporting services.

### 4. Deploy to cloud

Refer to the [Deployment Guide](docs/deployment.md) for GCP Cloud Run and Fly.io deployment instructions.

---

## 📁 Project Structure

```
prefect-ai-stack/
├── flows/
│   ├── cloud_runner_docker.py        # Prefect Cloud Runner entry point
│   ├── bananaflow/                   # Visual workflow engine
│   │   ├── executor.py               # BananaFlow → Prefect flow converter
│   │   ├── gemini_tasks.py           # Gemini AI Prefect tasks
│   │   └── api.py                    # FastAPI backend
│   └── scrapers/                     # Data collection flows
│       ├── niche_search_flow.py      # Amazon niche search
│       ├── md_enrichment_flow.py     # Product enrichment via Oxylabs
│       ├── niche_competition_flow.py # AI competition analysis
│       ├── zombie_watchdog_flow.py   # Stuck run cleanup
│       ├── workflow_settings.py      # Shared flow configuration
│       ├── oxylabs_client.py         # Oxylabs API client
│       └── merch_detector.py         # Merch product detection logic
├── bananaflow-ui/                    # Visual workflow editor (React)
├── docker-compose.yml                # Local development stack
├── Dockerfile.cloudrun               # Cloud Run worker image
├── Dockerfile.bananaflow-api         # BananaFlow API image
├── docs/                             # Documentation & PRDs
└── configs/                          # Database initialization
```

---

## 🔑 Environment Variables

| Variable | Description |
|----------|-------------|
| `PREFECT_API_URL` | Prefect Cloud API endpoint |
| `PREFECT_API_KEY` | Prefect Cloud API key |
| `TSHIRT_DB_HOST` | CockroachDB host |
| `TSHIRT_DB_PORT` | CockroachDB port |
| `TSHIRT_DB_NAME` | Database name |
| `TSHIRT_DB_USER` | Database user |
| `TSHIRT_DB_PASSWORD` | Database password |
| `PGSSLMODE` | PostgreSQL SSL mode (e.g. `verify-full`) |
| `PGSSLROOTCERT` | Path to SSL root certificate |
| `RAPIDAPI_KEYS` | RapidAPI key(s) for Amazon Data Scraper |
| `GEMINI_API_KEY` | Google Gemini API key |
| `ENRICHMENT_KEYWORD_ORDER` | Keyword processing priority order |

> ⚠️ **Never commit credentials to the repository.** Use `.env` files or a secrets manager.

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
