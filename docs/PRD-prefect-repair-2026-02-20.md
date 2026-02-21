# PRD: Prefect Stack Emergency Repair

## 1. Problem Statement

Prefect workflow stack is in **critical state**. Discovered during health check on 2026-02-20:

- **12 zombie runs** stuck for 20-23 hours, blocking ALL concurrency slots
- **50+ scheduled runs** queued and unable to start (concurrency starvation)
- **10 consecutive failures** in `oxylabs-niche-search` from a type-safety bug
- **0 completed runs** for `niche-competition-analyzer` and `keyword-pipeline` — they have NEVER successfully completed
- **No zombie detection** — system has no mechanism to detect or clean up stuck runs

The system is functionally **dead** — no new work is being processed.

---

## 2. Root Cause Analysis

### RCA-1: Missing Type Guard → `AttributeError` (CRASH)

**File:** `niche_search_flow.py:246`  
**Error:** `'list' object has no attribute 'get'`  
**Frequency:** 10 failures in 3 hours (11:36–14:22 on Feb 20)

```python
# BUG: content["results"] is sometimes a list, not a dict
page_organic = content.get("results", {}).get("organic", [])
```

Oxylabs API returns `content.results` as `list` under certain conditions (empty results, rate limit, different endpoint version). Code assumes always `dict`.

**Impact:** Every affected keyword crashes the entire flow run (1 retry, then fail). Keywords go back to queue and trigger infinite retry loops.

### RCA-2: Missing Flow Timeout → Zombie Runs (CRITICAL)

**File:** `niche_search_flow.py:460`
```python
@flow(name="oxylabs-niche-search", log_prints=True)  # ← NO timeout_seconds!
```

This is the ONLY flow without `timeout_seconds`. Compare:
- `md-enrichment-flow`: timeout=7200s (2h)
- `niche-competition-analyzer`: timeout=2700s (45min)
- `keyword-pipeline`: timeout=14400s (4h)
- `oxylabs-niche-search`: **NO TIMEOUT** ← !!!

When an API call or DB write hangs (network issue, Oxylabs downtime, DB lock), the run blocks **forever**, consuming a concurrency slot permanently.

### RCA-3: Timeout Not Enforced in Docker (SYSTEMIC)

Even flows WITH `timeout_seconds` have zombie runs:
- `niche-competition-analyzer` (timeout=2700s/45min) has a run stuck for **22 hours**
- `md-enrichment-flow` (timeout=7200s/2h) has runs stuck for **22 hours**

Prefect's `timeout_seconds` uses Python signals (`SIGALRM`), which **do not work** in:
- Multi-threaded contexts (e.g., `ThreadPoolExecutor` in niche-competition)
- Docker containers with certain signal handling
- Blocking I/O operations (network sockets)

**This means all flow timeouts are unreliable.**

### RCA-4: Concurrency Starvation (CASCADING)

**Work pool:** `default-pool`, concurrency=6

Current state: **14 runs marked "RUNNING"**, 12 of which are zombies. Worker can't pick up new work because it thinks all slots are full. Result:
- 25 `niche-competition-analyzer` runs SCHEDULED, waiting
- 24 `md-enrichment-flow` runs SCHEDULED, waiting
- 5 `keyword-pipeline` runs SCHEDULED, waiting

Even healthy flows are blocked because zombies occupy all slots.

### RCA-5: Similar Type Bug in `md_enrichment_flow.py` (LATENT)

**File:** `md_enrichment_flow.py:52-65`
```python
for sr in content.get("sales_rank", content.get("sales_ranks", [])):
    # If sales_rank is a dict instead of list → iterates over keys (strings)
    ladder = sr.get("ladder", [])  # AttributeError if sr is a string
```

Not crashing yet (103/103 completed) but will crash when Oxylabs returns `sales_rank` as dict (observed in other flows). Ticking time bomb.

---

## 3. Architecture Overview

```
┌─────────────────────────────────────────────────────────┐
│ Docker Compose Stack                                     │
├──────────────────┬──────────────────────────────────────┤
│ prefect           │ Server + API (port 4200)             │
│ prefect-worker    │ ProcessWorker, concurrency=6         │
│ scraper-runner    │ oxylabs-niche-search, niche-comp     │
│ scraper-runner-dev│ Dev version of scraper               │
│ md-enrichment-run │ md-enrichment-flow                   │
│ keyword-research  │ keyword-pipeline, keyword-research   │
│ postgres          │ Prefect metadata DB                  │
│ postgres-tshirt   │ Product data DB (tshirt_db)          │
│ hasura            │ GraphQL API (port 8080)              │
│ prometheus        │ Metrics (port 9090) — UNHEALTHY      │
│ grafana           │ Dashboards (port 3000)               │
│ md-parser         │ MerchDominator parser (port 8091)    │
│ pyinvoke-api      │ Task management (port 8081)          │
│ blackbox-exporter │ Probes — UNHEALTHY                   │
└──────────────────┴──────────────────────────────────────┘
```

### Flow Dependencies
```
keyword-pipeline ─→ keyword-research-flow ─→ keyword-snowball-flow
                                           ─→ keyword-bs-check-flow

oxylabs-niche-search (standalone, reads keyword_queue/queue.json)

md-enrichment-flow (standalone, reads keyword_research_products table)

niche-competition-analyzer ─→ Marvin AI (deepseek-v3 via CLI-proxy)
                            ─→ trademark-checker (USPTO API)
```

---

## 4. Scope

### In Scope
1. **Emergency triage** — cancel zombies, restore throughput
2. **Bug fix** — type guards for API response parsing
3. **Zombie prevention** — reliable timeout mechanism
4. **Monitoring** — zombie detection and auto-cleanup
5. **Validation** — verify all flows complete successfully

### Out of Scope
- New feature development
- Performance optimization beyond zombie prevention
- Dashboard changes
- Schema changes to tshirt_db
- Prometheus/Grafana repair (separate issue)

---

## 5. Success Criteria

| Metric | Current | Target |
|--------|---------|--------|
| Zombie runs | 12 | 0 |
| Scheduled queue | 50+ | < 5 |
| niche-competition completed | 0 ever | ≥ 1 per hour |
| keyword-pipeline completed | 0 ever | ≥ 1 per 4h |
| oxylabs-niche-search failures | 10/28 (36%) | < 5% |
| Max run duration before kill | ∞ (no limit) | 1h (niche-search), 45min (competition) |
| Zombie detection time | never | < 10 min |

---

## 6. Solution Design

### 6.1 Emergency Triage (Immediate)
Cancel all 12 zombie runs via Prefect API → free concurrency → queued runs start flowing.

### 6.2 Bug Fix: Type Guard (niche_search_flow.py:246)
```python
# BEFORE (buggy):
page_organic = content.get("results", {}).get("organic", [])

# AFTER (safe):
inner_results = content.get("results", {})
if isinstance(inner_results, dict):
    page_organic = inner_results.get("organic", [])
else:
    log.warning(f"Unexpected results type: {type(inner_results).__name__}, skipping page {page}")
    page_organic = []
```

### 6.3 Bug Fix: Type Guard (md_enrichment_flow.py:52)
```python
# BEFORE (fragile):
for sr in content.get("sales_rank", content.get("sales_ranks", [])):

# AFTER (safe):
raw_ranks = content.get("sales_rank", content.get("sales_ranks", []))
if isinstance(raw_ranks, dict):
    raw_ranks = [raw_ranks]
elif not isinstance(raw_ranks, list):
    raw_ranks = []
for sr in raw_ranks:
    if not isinstance(sr, dict):
        continue
```

### 6.4 Flow Timeout: Add to niche_search_flow
```python
# Add timeout_seconds to prevent infinite runs
@flow(name="oxylabs-niche-search", log_prints=True, timeout_seconds=3600)
```

### 6.5 Zombie Prevention: Watchdog Task
Create a lightweight Prefect task that runs every 5 minutes:
1. Query Prefect API for runs in RUNNING state > X minutes
2. Cancel runs exceeding threshold
3. Log cancelled runs for alerting

Thresholds:
- `md-enrichment-flow`: > 2h → cancel
- `oxylabs-niche-search`: > 1h → cancel
- `niche-competition-analyzer`: > 45min → cancel
- `keyword-pipeline`: > 4h → cancel
- `keyword-research-flow`: > 2h → cancel

### 6.6 Docker-Level Safeguard
Add `--stop-timeout` and health checks to runner containers in `docker-compose.yml` so Docker itself kills stuck processes.

---

## 7. Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Cancelling zombies triggers re-runs from schedule | High | Pause schedules before cancel, resume after verification |
| Bug fix changes API parsing, breaks working paths | Low | Only add `isinstance()` guards, don't change happy path |
| Watchdog cancels legitimate long runs | Medium | Set thresholds 2x above normal max duration |
| Prefect signal timeout still fails in Docker | High | Watchdog is the true safeguard, flow timeout is defense-in-depth |
| 50 queued runs all start simultaneously | High | Concurrency=6 limits this, but monitor after unblock |

---

## 8. Rollout Plan

1. **Phase 1: Triage** — Cancel zombies, verify concurrency restored
2. **Phase 2: Fix** — Deploy bug fixes to Docker containers
3. **Phase 3: Harden** — Add watchdog, verify all flows complete
4. **Phase 4: Validate** — Monitor 2h, confirm 0 new zombies, all flows healthy
