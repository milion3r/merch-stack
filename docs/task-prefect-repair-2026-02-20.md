# Task Plan: Prefect Stack Emergency Repair

**PRD:** `docs/PRD-prefect-repair-2026-02-20.md`  
**Status:** ✅ Phase 1-3 COMPLETE, Phase 4 IN PROGRESS  
**Priority:** CRITICAL — system is non-functional

---

## Phase 1: Emergency Triage 🚨

### T1.1: Cancel Zombie Runs
**Goal:** Free concurrency slots, unblock 50+ queued runs

- [x] **T1.1.1** List all RUNNING runs older than 2 hours via Prefect API
  ```
  POST /api/flow_runs/filter — state=RUNNING, check start_time < now - 2h
  ```
- [x] **T1.1.2** Cancel each zombie run via API
  ```
  POST /api/flow_runs/{id}/set_state — type=CANCELLED
  ```
  **Zombie run IDs (12 runs):**
  | Run ID | Flow | Age |
  |--------|------|-----|
  | a8f9c50b-7f5a-4031-b2d9-a5bbc314df10 | keyword-research-flow | 22.5h |
  | 019c76c2-d195-7772-b9c1-04bd0b4caa56 | md-enrichment-flow | 22.5h |
  | 019c76c2-d195-7f20-8011-35cd02fec5d4 | md-enrichment-flow | 22.5h |
  | 019c7728-5e4b-7143-9fd6-08280b1eb29e | niche-competition-analyzer | 22h |
  | de11e948-2050-4aac-a416-c2ebf224f4eb | oxylabs-niche-search | 21.8h |
  | 019c76d8-2b21-79bd-ae6a-5d4ca6114d08 | md-enrichment-flow | 21.8h |
  | 84824860-a080-4af0-84bb-d5fe730345d5 | oxylabs-niche-search | 21.8h |
  | 3b3a822c-04cd-466f-b10b-4b22f440f86e | md-enrichment-flow | 21.7h |
  | 019c76c2-d195-7fb2-813d-987edb05bac3 | md-enrichment-flow | 21.6h |
  | c6e57bb8-bc1d-46a9-be68-a494f90794e3 | oxylabs-niche-search | 20.6h |
  | 4afcd1ac-2a7e-45b1-a6fe-e3625e730a94 | keyword-research-flow | 9.2h |
  | 019c7728-5e4b-706f-ba9f-71409eefd81c | niche-competition-analyzer | pending(stuck) |

- [x] **T1.1.3** Verify concurrency freed — check work pool shows 0 running
- [x] **T1.1.4** Monitor — confirm queued runs start picking up within 2 minutes

### T1.2: Pause Problematic Schedules (Temporary)
**Goal:** Prevent queue pile-up while fixing bugs

- [x] **T1.2.1** Pause `niche-competition` schedule (*/10 — generates 6 runs/hour)
  ```
  PATCH /api/deployments/{id} — schedule.active=false
  ```
- [x] **T1.2.2** Keep `md-enrichment` active (healthy flow, just blocked by zombies)
- [x] **T1.2.3** Keep `keyword-pipeline` active (needs first successful run to debug)

### T1.3: Kill Orphan Docker Processes
**Goal:** Ensure zombie processes are actually dead at OS level

- [x] **T1.3.1** Exec into runner containers, check for orphan Python processes
  ```bash
  # Result: All clean — only main process running in each container
  ```
- [x] **T1.3.2** Kill any orphan processes with runtime > 2h
- [x] **T1.3.3** Repeat for all runner containers (scraper-runner, md-enrichment-runner, keyword-research-runner)

---

## Phase 2: Bug Fixes 🔧

### T2.1: Fix Type Guard — `niche_search_flow.py:246`
**RCA:** `content["results"]` is sometimes `list` not `dict` → `.get()` crashes
**File:** `flows/scrapers/niche_search_flow.py`

- [x] **T2.1.1** Replace line 246:
  ```python
  # BEFORE:
  page_organic = content.get("results", {}).get("organic", [])
  
  # AFTER:
  inner_results = content.get("results", {})
  if isinstance(inner_results, dict):
      page_organic = inner_results.get("organic", [])
  else:
      log.warning(f"  Page {page}: results is {type(inner_results).__name__}, expected dict — skipping")
      page_organic = []
  ```
- [x] **T2.1.2** Add same guard to competition check (line ~193 `get_competition_count` response):
  ```python
  comp = client.get_competition_count(keyword, domain=marketplace)
  # Verify comp is dict before .get()
  if not isinstance(comp, dict):
      log.warning(f"Competition response is {type(comp).__name__}, skipping")
      comp = {}
  ```
- [x] **T2.1.3** Verify fix doesn't break happy path — check that dict response still works

### T2.2: Fix Type Guard — `md_enrichment_flow.py:52-65`
**RCA:** `sales_rank` may be dict instead of list → iterating over dict keys breaks `.get("ladder")`
**File:** `flows/scrapers/md_enrichment_flow.py`

- [x] **T2.2.1** Add type normalization before the loop (line 52):
  ```python
  # BEFORE:
  for sr in content.get("sales_rank", content.get("sales_ranks", [])):
  
  # AFTER:
  raw_ranks = content.get("sales_rank", content.get("sales_ranks", []))
  if isinstance(raw_ranks, dict):
      raw_ranks = [raw_ranks]
  elif not isinstance(raw_ranks, list):
      raw_ranks = []
  for sr in raw_ranks:
      if not isinstance(sr, dict):
          continue
  ```
- [x] **T2.2.2** Apply same fix to fallback block (lines 60-65):
  ```python
  # BEFORE (line 61):
  ranks = content.get("sales_rank", content.get("sales_ranks", []))
  if ranks:
      bsr = ranks[0].get("rank")
  
  # AFTER:
  ranks = content.get("sales_rank", content.get("sales_ranks", []))
  if isinstance(ranks, dict):
      ranks = [ranks]
  elif not isinstance(ranks, list):
      ranks = []
  if ranks and isinstance(ranks[0], dict):
      bsr = ranks[0].get("rank")
  ```

### T2.3: Add Flow Timeout — `niche_search_flow.py`
**RCA:** Only flow without `timeout_seconds` → infinite zombie potential
**File:** `flows/scrapers/niche_search_flow.py`

- [x] **T2.3.1** Add timeout to flow decorator (line 460):
  ```python
  # BEFORE:
  @flow(name="oxylabs-niche-search", log_prints=True)
  
  # AFTER:
  @flow(name="oxylabs-niche-search", log_prints=True, timeout_seconds=3600)
  ```
  Rationale: Normal runs take 30-40min. 1h gives 50% buffer.

### T2.4: Add Task-Level Timeouts (Defense in Depth)
**RCA:** Flow-level timeout unreliable in Docker (signal-based). Task timeouts add second layer.

- [x] **T2.4.1** Add timeout to `search_and_enrich_keyword` task (line 143):
  ```python
  @task(name="search-and-enrich-keyword", retries=1, retry_delay_seconds=30, 
        cache_policy=NO_CACHE, timeout_seconds=600)  # 10 min per keyword max
  ```
- [x] **T2.4.2** Add timeout to `search-competition` task in niche_competition_flow.py (line 140):
  ```python
  @task(name="search-competition", retries=1, retry_delay_seconds=10, 
        cache_policy=NO_CACHE, timeout_seconds=300)  # 5 min max
  ```
- [x] **T2.4.3** Add timeout to `classify-competition` task (line 188):
  ```python
  @task(name="classify-competition", cache_policy=NO_CACHE, timeout_seconds=120)
  ```
- [x] **T2.4.4** Add timeout to `generate-assessment` task (line 309):
  ```python
  @task(name="generate-assessment", cache_policy=NO_CACHE, timeout_seconds=60)
  ```

---

## Phase 3: Zombie Prevention 🛡️

### T3.1: Create Zombie Watchdog Flow
**Goal:** Automatically detect and cancel runs exceeding time limits
**File:** NEW → `flows/scrapers/zombie_watchdog_flow.py`

- [x] **T3.1.1** Create watchdog flow with the following logic:
  ```python
  @flow(name="zombie-watchdog", timeout_seconds=120)
  def zombie_watchdog():
      """Cancel runs stuck longer than their threshold."""
      THRESHOLDS = {
          "oxylabs-niche-search": 3600,       # 1h
          "md-enrichment-flow": 7200,          # 2h
          "niche-competition-analyzer": 2700,  # 45min
          "keyword-pipeline": 14400,           # 4h
          "keyword-research-flow": 7200,       # 2h
      }
      # Query API for RUNNING runs, cancel if over threshold
  ```
- [x] **T3.1.2** Register watchdog deployment with cron `*/5 * * * *` (every 5 min)
- [ ] **T3.1.3** Add watchdog to separate work queue to avoid blocking by its own targets

### T3.2: Add Content Type Validation Helper
**Goal:** Centralize API response validation to prevent future type bugs
**File:** `flows/scrapers/oxylabs_client.py` (add method)

- [ ] **T3.2.1** Add response validation method:
  ```python
  @staticmethod
  def safe_parse_content(raw_response: dict) -> dict:
      """Safely extract content from Oxylabs response with type guards."""
      if not isinstance(raw_response, dict):
          return {}
      results = raw_response.get("results", [])
      if not isinstance(results, list) or not results:
          return {}
      content = results[0].get("content", {}) if isinstance(results[0], dict) else {}
      return content if isinstance(content, dict) else {}
  ```
- [ ] **T3.2.2** Refactor `niche_search_flow.py` to use `safe_parse_content()` (optional, lower priority)

---

## Phase 4: Deploy & Validate ✅

### T4.1: Deploy Fixes to Docker
- [x] **T4.1.1** Copy fixed files to Docker volume mount:
  ```bash
  # Files are mounted from host, just need container restart
  docker restart prefect-stack-scraper-runner-1
  docker restart prefect-stack-scraper-runner-dev-1
  docker restart prefect-stack-md-enrichment-runner-1
  docker restart prefect-stack-keyword-research-runner-1
  ```
- [x] **T4.1.2** Verify containers come up healthy:
  ```bash
  docker ps --filter "name=prefect-stack" --format "{{.Names}} {{.Status}}"
  ```
- [x] **T4.1.3** Resume paused schedules (if any were paused in T1.2)

### T4.2: Validate oxylabs-niche-search Fix
- [ ] **T4.2.1** Trigger manual run of `oxylabs-niche-search` with a test keyword
- [ ] **T4.2.2** Wait for completion (should take 5-10 min)
- [ ] **T4.2.3** Verify state=COMPLETED, no AttributeError in logs
- [ ] **T4.2.4** Check that products were saved to DB

### T4.3: Validate niche-competition-analyzer
- [ ] **T4.3.1** Trigger manual run of `niche-competition-analyzer`
- [ ] **T4.3.2** Monitor logs — should process products, use AI, complete in < 45min
- [ ] **T4.3.3** Verify first EVER completed run appears

### T4.4: Validate keyword-pipeline
- [ ] **T4.4.1** Trigger manual run with `test_mode=True`
- [ ] **T4.4.2** Monitor Phase 1 (bs-check), Phase 2 (research), Phase 3 (snowball)
- [ ] **T4.4.3** Verify first EVER completed run appears

### T4.5: Monitor Health (2-hour window)
- [ ] **T4.5.1** After 30 min: Check all scheduled runs are being picked up
- [ ] **T4.5.2** After 1h: Verify 0 new zombie runs
- [ ] **T4.5.3** After 2h: Full health report:
  - All flows have completed runs
  - Scheduled queue < 5
  - No RUNNING runs > 1h
  - Watchdog has executed at least 1 clean cycle

---

## Phase 5: Documentation & Cleanup 📝

### T5.1: Update Flow Documentation
- [ ] **T5.1.1** Add "Known Issues" section to existing docs noting the type-guard fixes
- [ ] **T5.1.2** Document zombie watchdog: thresholds, behavior, how to adjust

### T5.2: Cleanup Stale Scheduled Runs
- [ ] **T5.2.1** After Phase 4 validation, cancel excess scheduled runs (keep only next scheduled)
  ```
  niche-competition: 25 scheduled → keep 1
  md-enrichment: 24 scheduled → keep 1
  keyword-pipeline: 5 scheduled → keep 1
  ```
- [ ] **T5.2.2** Verify schedules continue generating new runs normally

### T5.3: Health Check Monitoring
- [ ] **T5.3.1** Check Prometheus (currently UNHEALTHY) — low priority, separate issue
- [ ] **T5.3.2** Check blackbox-exporter (currently UNHEALTHY) — low priority, separate issue

---

## Summary

| Phase | Tasks | Priority | Dependencies |
|-------|-------|----------|-------------|
| P1: Triage | T1.1–T1.3 | 🔴 CRITICAL | None |
| P2: Bug Fix | T2.1–T2.4 | 🔴 CRITICAL | After P1 |
| P3: Prevention | T3.1–T3.2 | 🟡 HIGH | After P2 |
| P4: Validate | T4.1–T4.5 | 🔴 CRITICAL | After P2 |
| P5: Docs | T5.1–T5.3 | 🟢 LOW | After P4 |

**Total tasks:** 5 phases, 15 tasks, 42 subtasks
