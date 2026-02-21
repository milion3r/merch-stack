# Deployment Guide

Complete deployment guide for the Prefect AI Stack: Cloud Runner, BananaFlow API/UI, and monitoring dashboards.

---

## Prerequisites

| Tool / Service | Version / Notes |
|----------------|-----------------|
| Google Cloud SDK (`gcloud`) | Latest — for Cloud Run deployments |
| Fly.io CLI (`flyctl`) | Latest — for dashboard deployments |
| Docker | 24+ recommended |
| Node.js | 20+ (required for BananaFlow UI build) |
| Python | 3.11+ |
| Prefect Cloud account | Hobby plan (free tier) |
| CockroachDB Serverless | Free cluster at cockroachlabs.cloud |
| RapidAPI key(s) | For Amazon Data Scraper endpoint |
| Google Gemini API key | For AI enrichment features |

---

## 1. Local Development (Docker Compose)

### Quick Start

```bash
# Copy and configure environment variables
cp .env.example .env  # edit with your actual values

# Start the full local stack
docker-compose up -d

# Verify all services are running
docker-compose ps

# Follow logs (cloud-runner is the main service)
docker-compose logs -f cloud-runner
```

### What Docker Compose Starts

| Service | Description |
|---------|-------------|
| **PostgreSQL** | Local database for Prefect metadata and workflow state |
| **cloud-runner** | Main Prefect worker — executes flows (keyword research, enrichment, scraping) |

> **Note:** In local mode, flows connect to the local PostgreSQL instance. For production data (CockroachDB), set the `TSHIRT_DB_*` variables in your `.env` file.

### Stopping the Stack

```bash
docker-compose down          # stop containers
docker-compose down -v       # stop and remove volumes (deletes local DB data)
```

---

## 2. GCP Cloud Run Deployment

### 2a. Cloud Runner (Prefect Flows)

The Cloud Runner is the core service — it executes all Prefect flows (keyword research, product scraping, enrichment).

#### Authenticate and Configure

```bash
gcloud auth login
gcloud config set project YOUR_PROJECT_ID
```

#### Create Artifact Registry (One-Time)

```bash
gcloud artifacts repositories create prefect-runners \
  --repository-format=docker \
  --location=us-central1 \
  --description="Prefect Cloud Runner images"
```

#### Build the Image

```bash
gcloud builds submit \
  --config=cloudbuild-runner.yaml \
  --ignore-file=.gcloudignore
```

#### Deploy to Cloud Run

```bash
gcloud run deploy prefect-cloud-runner \
  --image us-central1-docker.pkg.dev/PROJECT/prefect-runners/cloud-runner:latest \
  --region us-central1 \
  --memory 512Mi \
  --cpu 1 \
  --min-instances 1 \
  --no-cpu-throttling \
  --set-env-vars "\
PREFECT_API_URL=https://api.prefect.cloud/api/accounts/ACCOUNT_ID/workspaces/WORKSPACE_ID,\
PREFECT_API_KEY=pnu_XXXX,\
TSHIRT_DB_HOST=your-cockroachdb-host,\
TSHIRT_DB_PORT=26257,\
TSHIRT_DB_NAME=defaultdb,\
TSHIRT_DB_USER=your_user,\
TSHIRT_DB_PASSWORD=your_password,\
PGSSLMODE=verify-full,\
RAPIDAPI_KEYS=key1;key2,\
GEMINI_API_KEY=your_gemini_key" \
  --port 8080
```

> **Important:** `--min-instances 1` and `--no-cpu-throttling` keep the runner warm so scheduled Prefect flows execute without cold-start delays.

### 2b. BananaFlow API

The API service provides REST endpoints for the BananaFlow UI to interact with Prefect flows and workflow data.

#### Build the Image

```bash
gcloud builds submit \
  --config=cloudbuild-api.yaml \
  --ignore-file=.gcloudignore
```

#### Deploy to Cloud Run

```bash
gcloud run deploy bananaflow-api \
  --image us-central1-docker.pkg.dev/PROJECT/prefect-runners/bananaflow-api:latest \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 256Mi \
  --port 8081 \
  --set-env-vars "\
PREFECT_API_URL=https://api.prefect.cloud/api/accounts/ACCOUNT_ID/workspaces/WORKSPACE_ID,\
PREFECT_API_KEY=pnu_XXXX"
```

### 2c. BananaFlow UI

The frontend application for managing workflows, viewing results, and triggering flows.

#### Build the Image

```bash
cd bananaflow-ui

gcloud builds submit \
  --tag us-central1-docker.pkg.dev/PROJECT/prefect-runners/bananaflow-ui:latest
```

#### Deploy to Cloud Run

```bash
gcloud run deploy bananaflow-ui \
  --image us-central1-docker.pkg.dev/PROJECT/prefect-runners/bananaflow-ui:latest \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 128Mi \
  --port 8080
```

> **Note:** The BananaFlow UI bakes `API_URL` at build time. If the API URL changes, you must rebuild and redeploy the UI image.

---

## 3. Fly.io Dashboard Deployment

Two dashboards are deployed on Fly.io: **Keyword Research Dashboard** and **Enrichment Monitor Dashboard**.

### Keyword Research Dashboard

```bash
cd keyword-research-dashboard

# Initialize Fly app (first time only)
flyctl launch --name merch-keyword-dashboard --region arn

# Set database secrets
flyctl secrets set \
  DB_HOST=your-cockroachdb-host \
  DB_PORT=26257 \
  DB_NAME=defaultdb \
  DB_USER=your_user \
  DB_PASSWORD=your_password

# Deploy
flyctl deploy
```

### Enrichment Monitor Dashboard

```bash
cd md-enrichment-dashboard

# Initialize Fly app (first time only)
flyctl launch --name merch-enrichment-dashboard --region arn

# Set database secrets
flyctl secrets set \
  DB_HOST=your-cockroachdb-host \
  DB_PORT=26257 \
  DB_NAME=defaultdb \
  DB_USER=your_user \
  DB_PASSWORD=your_password

# Deploy
flyctl deploy
```

> **Region `arn`** = Stockholm. Both dashboards use Fly.io free tier with shared CPU and 256MB RAM.

---

## 4. CockroachDB Setup

CockroachDB Serverless is the shared production database for all services.

### Steps

1. **Create a free cluster** at [cockroachlabs.cloud](https://cockroachlabs.cloud)
2. **Download the CA certificate** — required for `verify-full` SSL mode
3. **Create a database user** with a strong password
4. **Run schema migrations** — reference the `configs/` directory for SQL scripts:
   ```bash
   cockroach sql --url "postgresql://USER:PASSWORD@HOST:26257/defaultdb?sslmode=verify-full&sslrootcert=PATH_TO_CERT" \
     < configs/schema.sql
   ```
5. **Verify connectivity**:
   ```bash
   cockroach sql --url "postgresql://USER:PASSWORD@HOST:26257/defaultdb?sslmode=verify-full&sslrootcert=PATH_TO_CERT" \
     -e "SELECT count(*) FROM information_schema.tables;"
   ```

---

## 5. Prefect Cloud Setup

1. **Create an account** at [app.prefect.cloud](https://app.prefect.cloud) (Hobby plan is free)
2. **Create a workspace** (or use the default one)
3. **Generate an API key**: Settings → API Keys → Create API Key
4. **Set environment variables** on all services that need Prefect access:
   ```bash
   export PREFECT_API_URL="https://api.prefect.cloud/api/accounts/ACCOUNT_ID/workspaces/WORKSPACE_ID"
   export PREFECT_API_KEY="pnu_XXXXXXXXXXXX"
   ```
5. **Verify connection**:
   ```bash
   prefect cloud workspace ls
   ```

---

## 6. Environment Variables Reference

Complete reference of all environment variables used across services. **Never commit actual values — use `.env` files locally and secrets management in production.**

| Variable | Required By | Description |
|----------|-------------|-------------|
| `PREFECT_API_URL` | Cloud Runner, BananaFlow API | Prefect Cloud workspace API URL |
| `PREFECT_API_KEY` | Cloud Runner, BananaFlow API | Prefect Cloud API key |
| `TSHIRT_DB_HOST` | Cloud Runner, Dashboards | CockroachDB hostname |
| `TSHIRT_DB_PORT` | Cloud Runner, Dashboards | CockroachDB port (default: `26257`) |
| `TSHIRT_DB_NAME` | Cloud Runner, Dashboards | Database name (default: `defaultdb`) |
| `TSHIRT_DB_USER` | Cloud Runner, Dashboards | Database user |
| `TSHIRT_DB_PASSWORD` | Cloud Runner, Dashboards | Database password |
| `PGSSLMODE` | Cloud Runner, Dashboards | SSL mode — use `verify-full` for CockroachDB |
| `PGSSLROOTCERT` | Cloud Runner | Filesystem path to CockroachDB CA certificate |
| `RAPIDAPI_KEYS` | Cloud Runner | Semicolon-separated RapidAPI keys for Amazon Data Scraper |
| `GEMINI_API_KEY` | Cloud Runner, BananaFlow UI | Google Gemini API key for AI features |
| `ENRICHMENT_KEYWORD_ORDER` | Cloud Runner | Keyword processing order: `normal` or `reverse` |
| `DB_HOST` | Dashboards (Fly.io) | CockroachDB hostname (Fly secrets) |
| `DB_PORT` | Dashboards (Fly.io) | CockroachDB port (Fly secrets) |
| `DB_NAME` | Dashboards (Fly.io) | Database name (Fly secrets) |
| `DB_USER` | Dashboards (Fly.io) | Database user (Fly secrets) |
| `DB_PASSWORD` | Dashboards (Fly.io) | Database password (Fly secrets) |
| `PORT` | Dashboards (Fly.io) | HTTP port — auto-set by Fly.io |

---

## 7. Updating Services

### Cloud Runner

```bash
# Rebuild image
gcloud builds submit --config=cloudbuild-runner.yaml --ignore-file=.gcloudignore

# Deploy new revision
gcloud run deploy prefect-cloud-runner \
  --image us-central1-docker.pkg.dev/PROJECT/prefect-runners/cloud-runner:latest \
  --region us-central1

# Verify health check
curl -s https://prefect-cloud-runner-HASH.run.app/health
```

### BananaFlow API

```bash
gcloud builds submit --config=cloudbuild-api.yaml --ignore-file=.gcloudignore

gcloud run deploy bananaflow-api \
  --image us-central1-docker.pkg.dev/PROJECT/prefect-runners/bananaflow-api:latest \
  --region us-central1
```

### BananaFlow UI

```bash
cd bananaflow-ui

# Rebuild (API_URL is baked at build time — ensure it's correct)
gcloud builds submit \
  --tag us-central1-docker.pkg.dev/PROJECT/prefect-runners/bananaflow-ui:latest

gcloud run deploy bananaflow-ui \
  --image us-central1-docker.pkg.dev/PROJECT/prefect-runners/bananaflow-ui:latest \
  --region us-central1
```

> **Reminder:** If the BananaFlow API URL changes, you must rebuild the UI image — the API endpoint is embedded at build time.

### Dashboards (Fly.io)

```bash
cd keyword-research-dashboard   # or md-enrichment-dashboard
flyctl deploy
```

Fly.io builds from the `Dockerfile` in the project directory. No separate image push step needed.

---

## 8. Monitoring

### Prefect Cloud Dashboard

- **URL**: [app.prefect.cloud](https://app.prefect.cloud)
- Monitor flow runs, check for failures, view run history
- Set up notifications for failed flows (Prefect Automations)

### GCP Cloud Run Console

- **URL**: [console.cloud.google.com/run](https://console.cloud.google.com/run)
- View CPU/memory usage, request count, latency
- Check active revisions and traffic splitting

### Cloud Run Logs

```bash
# View recent logs for a service
gcloud run services logs read prefect-cloud-runner --region us-central1 --limit 100

# Stream logs in real-time
gcloud run services logs tail prefect-cloud-runner --region us-central1

# View logs for BananaFlow API
gcloud run services logs read bananaflow-api --region us-central1 --limit 50
```

### Fly.io Dashboard Logs

```bash
# View dashboard logs
flyctl logs --app merch-keyword-dashboard
flyctl logs --app merch-enrichment-dashboard

# Check app status
flyctl status --app merch-keyword-dashboard
```

### Health Checks

| Service | Health Endpoint |
|---------|----------------|
| Cloud Runner | `GET /health` on Cloud Run URL |
| BananaFlow API | `GET /health` on Cloud Run URL |
| Keyword Dashboard | `GET /` on Fly.io URL |
| Enrichment Dashboard | `GET /` on Fly.io URL |
