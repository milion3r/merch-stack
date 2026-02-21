# Analiza Migracji: Self-Hosted → Prefect Cloud Hobby Plan

## TL;DR

**VERDICT: ✅ OPŁACALNE** — Prefect Cloud Hobby (darmowy) pozwala na użycie **własnego compute (unmetered!)** + daje hosted UI, automations i alerting. Z 8 kontami Hobby mamy **40 deploymentów, 8 work pools, 40 automations** — zero konsolidacji potrzebnej.

---

## ⚡ UPDATE: STRATEGIA 8 KONT HOBBY

### Zasoby łączne (8× Hobby):

| Zasób | 1 konto | 8 kont | Nasze potrzeby |
|-------|---------|--------|----------------|
| Deploymenty | 5 | **40** | 11 (27% użyte) |
| Work Pools | 1 | **8** | 1-2 potrzebne |
| Automations | 5 | **40** | ~5-8 potrzebne |
| Serverless | 500 min | **4000 min** | opcjonalne |
| Users | 2/konto | 2/konto | 1 dev |
| API Rate | 250/min | 250/min/konto | ~120 peak |
| Webhooks | ✅ | ✅ ×8 | ✅ |

### Czego NIE MOŻNA przenieść na Cloud (zostaje na Docker):

| Komponent | Dlaczego zostaje | Rozwiązanie |
|-----------|-----------------|-------------|
| **postgres-tshirt** | Baza danych produktów (224k+ rekordów). Nie jest częścią Prefect. | Zostaje local |
| **prometheus + grafana** | Monitoring infrastruktury Docker/hardware. Prefect Cloud nie monitoruje naszych kontenerów. | Zostaje local |
| **md-parser** | Custom service (port 8091) parsujący markdown. Używany przez flows ale nie jest flow. | Zostaje local |
| **pyinvoke-api** | Custom REST API service. Nie jest workflow. | Zostaje local |
| **blackbox-exporter** | HTTP endpoint monitoring. Infra-level. | Zostaje local |
| **Docker runners** | Compute containers executing flows. Custom work pool = unmetered! | Zostaje local (ale bez Prefect overhead) |

### Co się ZMIENIA — usuwamy z Docker:

| Usuwamy | RAM | CPU | Zastąpione przez |
|---------|-----|-----|-----------------|
| `prefect` (server) | ~1 GB | 0.5 | Prefect Cloud |
| `postgres` (Prefect DB) | **1 GB** (limit, crashował!) | 1.0 | Prefect Cloud DB |
| `hasura` (GraphQL) | ~0.5 GB | 0.25 | Niepotrzebne |
| `prefect-worker` | ~0.5 GB | 0.25 | Cloud worker agent |
| **RAZEM** | **~3 GB** | **2.0 cores** | **$0** |

### Jedyny Cross-Account Blocker:

`keyword-pipeline` → `run_deployment("md-enrichment-flow/md-enrichment")` 

To jest jedyny cross-flow trigger w Prefect API. Działa TYLKO w obrębie jednego workspace. 

**3 opcje:**
1. **Trzymaj oba w tym samym koncie** (najprostsze) ✅ REKOMENDOWANE
2. Zamień `run_deployment` na webhook cross-account
3. Usuń trigger — md-enrichment i tak chodzi na cron `*/15` (sam się odpali)

---

## Optymalna Dystrybucja: 11 Deploymentów × 8 Kont

### 🏠 KONTO 1: "Core Pipeline" (4/5 slotów)
Flows z zależnościami — MUSZĄ być razem.

| Deployment | Cron | Powód |
|-----------|------|-------|
| keyword-pipeline | `0 */4 * * *` | Triggeruje md-enrichment |
| md-enrichment | `*/15 * * * *` | Triggerowany przez keyword-pipeline |
| marvin-keyword-discovery | `0 6,18 * * *` | Feeds keyword-pipeline |
| marvin-quality-gate | `0 5 * * *` | Monitoruje jakość pipeline |

**Work pool:** `docker-core` → scraper-runner + keyword-runner + md-runner
**Automations (5/5):**
1. Cancel stuck keyword-pipeline (>4h)
2. Cancel stuck md-enrichment (>2h)
3. Notify on failure (any flow)
4. Cancel stuck keyword sub-flows (>2h)
5. Daily summary webhook

### 🔍 KONTO 2: "Niche Intelligence" (2/5 slotów)

| Deployment | Cron | Powód |
|-----------|------|-------|
| niche-competition | `*/30 * * * *` | AI competition analysis |
| zombie-watchdog | `*/5 * * * *` | Monitoruje WSZYSTKIE konta* |

*Watchdog może monitorować inne konta via API keys

**Work pool:** `docker-niche` → scraper-runner
**Automations:**
1. Cancel stuck niche-competition (>45min)
2. Notify on niche-comp failure
3. Alert when zombie detected

### 🕷️ KONTO 3: "Scraping" (3/5 slotów)

| Deployment | Cron | Powód |
|-----------|------|-------|
| cf-scraping-24h | `30 */3 * * *` | CloudFlare scraping |
| intelligent-orchestrator | `0 */4 * * *` | Smart scheduling |
| tshirt-daily-4am | `0 4 * * *` | Daily scrape |

**Work pool:** `docker-scraping` → scraper-runner
**Automations:**
1. Cancel stuck cf-scraping (>1h)
2. Cancel stuck orchestrator (>2h)
3. Notify on scraping failures

### 📊 KONTO 4: "BSR & Competition" (2/5 slotów)

| Deployment | Cron | Powód |
|-----------|------|-------|
| tshirt-bsr-noon | `0 12 * * *` | Midday BSR check |
| tshirt-competition-weekly | `0 2 * * 0` | Weekly deep analysis |

**Work pool:** `docker-bsr` → scraper-runner
**Automations:**
1. Notify on BSR completion (with results summary)
2. Weekly report webhook

### 🧪 KONTO 5: "Dev/Staging" (0/5 slotów — reserved)
- Testowanie nowych flows przed produkcją
- Deployment preview environment
- A/B testing flow variants

### 📦 KONTA 6-8: "Future Expansion"
- Nowe nisze/markets (Amazon UK, DE, etc.)
- ML pipeline flows
- Custom scrapers
- Każde konto = 5 slotów + 500 min serverless + 5 automations

---

## Zaawansowana Strategia: Cross-Account Watchdog

Zombie-watchdog w Koncie 2 może monitorować WSZYSTKIE konta jeśli:
1. Zbiera API keys ze zmiennych środowiskowych
2. Odpytuje każde konto osobno
3. Canceluje zombie across all accounts

```python
# Koncept: multi-account watchdog
ACCOUNTS = {
    "core": {"api_url": "https://api.prefect.cloud/...", "api_key": "pnu_..."},
    "niche": {"api_url": "https://api.prefect.cloud/...", "api_key": "pnu_..."},
    "scraping": {"api_url": "https://api.prefect.cloud/...", "api_key": "pnu_..."},
    "bsr": {"api_url": "https://api.prefect.cloud/...", "api_key": "pnu_..."},
}
```

---

## Podsumowanie: Co Zostaje vs Co Odchodzi

```
╔══════════════════════════════════════════════════════════╗
║                 DOCKER HOST (ZOSTAJE)                   ║
║                                                         ║
║  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ║
║  │ postgres-    │  │ prometheus   │  │ grafana      │  ║
║  │ tshirt       │  │              │  │              │  ║
║  │ (224k prod)  │  │ (metrics)    │  │ (dashboards) │  ║
║  └──────────────┘  └──────────────┘  └──────────────┘  ║
║                                                         ║
║  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ║
║  │ md-parser    │  │ pyinvoke-api │  │ blackbox-    │  ║
║  │ (port 8091)  │  │              │  │ exporter     │  ║
║  └──────────────┘  └──────────────┘  └──────────────┘  ║
║                                                         ║
║  ┌────────────────────────────────────────────────────┐ ║
║  │            DOCKER RUNNERS (compute)                │ ║
║  │  scraper-runner | md-enrichment-runner |            │ ║
║  │  keyword-runner | scraper-runner-dev                │ ║
║  │  (poll Prefect Cloud, execute flows locally)       │ ║
║  └────────────────────────────────────────────────────┘ ║
╠══════════════════════════════════════════════════════════╣
║               USUNIĘTE Z DOCKER (-3GB RAM)              ║
║  ❌ prefect (server)  → Prefect Cloud                   ║
║  ❌ postgres (PrefectDB) → Prefect Cloud                ║
║  ❌ hasura (GraphQL)  → niepotrzebne                    ║
║  ❌ prefect-worker    → Cloud worker agent              ║
╠══════════════════════════════════════════════════════════╣
║              PREFECT CLOUD (8 KONT HOBBY)               ║
║                                                         ║
║  Konto 1: Core Pipeline    [4 deploy, 5 auto]          ║
║  Konto 2: Niche Intel      [2 deploy, 3 auto]          ║
║  Konto 3: Scraping         [3 deploy, 3 auto]          ║
║  Konto 4: BSR & Competition[2 deploy, 2 auto]          ║
║  Konto 5: Dev/Staging      [reserved]                   ║
║  Konta 6-8: Future         [15 deploy slots free]       ║
║                                                         ║
║  TOTAL: 40 slots, 11 used, 29 FREE                     ║
║  TOTAL: 40 automations, ~13 used, 27 FREE              ║
║  TOTAL: 4000 min serverless/mo (bonus)                  ║
╚══════════════════════════════════════════════════════════╝
```

---

## 1. Prefect Cloud Hobby — Co Dostajemy Za Darmo

| Feature | Hobby (Free) | Nasz self-hosted |
|---------|-------------|-----------------|
| **Użytkownicy** | 2 | unlimited |
| **Workspace** | 1 | 1 |
| **Deploymenty** | **5** ⚠️ | 11 (unlimited) |
| **Custom Work Pool** | **1 (UNMETERED!)** | 1 (unlimited) |
| **Serverless Credits** | 500 min/mo | N/A |
| **Automations** | **5** | 0 (manual) |
| **Logging & Alerting** | ✅ hosted | ✅ local |
| **Webhooks** | ✅ | ❌ brak |
| **API Rate Limit** | 250 req/min | unlimited |
| **Run Retention** | 7 dni | unlimited |
| **Koszt** | **$0** | ~$0 (Docker) + maintenance |

### 🔑 Kluczowe Odkrycie

**Custom Work Pool jest UNMETERED** — minuty z naszego Docker compute NIE liczą się do limitu 500 min. Możemy odpalać dowolną ilość flow runs na naszym hardware, a Prefect Cloud tylko ORCHESTRUJE (scheduling, UI, monitoring, automations).

---

## 2. Nasze Obecne 11 Deploymentów

| # | Deployment | Cron | Runs/mo | Avg Duration |
|---|-----------|------|---------|-------------|
| 1 | md-enrichment | `*/15 * * * *` | ~2880 | <1 min |
| 2 | niche-competition | `*/30 * * * *` | ~1440 | ~10 min |
| 3 | zombie-watchdog-5min | `*/5 * * * *` | ~8640 | <1 min |
| 4 | cf-scraping-24h | `30 */3 * * *` | ~240 | ~5-15 min |
| 5 | intelligent-orchestrator-4h | `0 */4 * * *` | ~180 | ~10-30 min |
| 6 | keyword-pipeline | `0 */4 * * *` | ~180 | ~60+ min |
| 7 | marvin-keyword-discovery | `0 6,18 * * *` | ~60 | ~5 min |
| 8 | marvin-quality-gate | `0 5 * * *` | ~30 | ~2 min |
| 9 | tshirt-daily-4am | `0 4 * * *` | ~30 | ~15 min |
| 10 | tshirt-bsr-noon | `0 12 * * *` | ~30 | ~15 min |
| 11 | tshirt-competition-weekly | `0 2 * * 0` | ~4 | ~30 min |

**Problem:** 11 deploymentów vs limit 5.

---

## 3. Plan Konsolidacji: 11 → 5 Deploymentów

### SLOT 1: `md-enrichment` ✅ (bez zmian)
- **Cron:** `*/15 * * * *`
- **Uzasadnienie:** Najczęstszy flow, core data pipeline, nie da się mergować

### SLOT 2: `niche-competition` ✅ (bez zmian)
- **Cron:** `*/30 * * * *`
- **Uzasadnienie:** AI competition analysis, freshly fixed, standalone

### SLOT 3: `keyword-pipeline` (MERGED + marvin-keyword-discovery)
- **Schedules:** `0 */4 * * *` + `0 6,18 * * *`
- **Zmiana:** Wbudować `marvin-keyword-discovery` jako sub-flow wewnątrz keyword-pipeline
- **Prefect wspiera multi-schedule** na jednym deploymencie

### SLOT 4: `tshirt-scraping` (MERGED: 3 → 1)
- **Schedules:** `0 4 * * *` + `0 12 * * *` + `0 2 * * 0`
- **Zmiana:** Wszystkie 3 deploymenty odwołują się do tego samego flow (`tshirt-daily-scrape`) — wystarczy 1 deployment z 3 harmonogramami
- **Parametry:** schedule distinguishes daily vs noon vs weekly via parameters

### SLOT 5: `orchestrator` (MERGED: cf-scraping + intelligent-orch)
- **Schedules:** `30 */3 * * *` + `0 */4 * * *`
- **Zmiana:** Oba to meta-orchestratory — logiczne połączenie w jednego

### ZASTĄPIONE PRZEZ AUTOMATIONS (0 deployment slots!):

| Dawny Deployment | → Automation Type |
|-----------------|-------------------|
| **zombie-watchdog-5min** | Automation: "Cancel runs stuck >60min" (wbudowane w Cloud!) |
| **marvin-quality-gate** | Automation: "Notify on flow failure" |

**Bonus:** Prefect Cloud Automations są lepsze niż nasz watchdog — działają na poziomie platformy (nie flow), więc nie mogą same zostać zombie!

---

## 4. API Rate Limit Analysis

```
Hobby limit: 250 req/min

Nasze szacowane peak usage:
  Worker heartbeats (1 worker):     ~10 req/min
  6 concurrent runs × heartbeats:   ~18 req/min
  Task state transitions:           ~30 req/min (burst)
  Log uploads:                      ~40 req/min (burst)
  Schedule polling:                 ~20 req/min
  ─────────────────────────────────────────
  PEAK TOTAL:                       ~118 req/min
  Hobby limit:                      250 req/min
  Margin:                           +132 req/min (53%) ✅
```

**Verdict:** Mieścimy się z zapasem. Przy 6 concurrent runs peak to ~120/min vs limit 250/min.

---

## 5. Co ZYSKUJEMY Migrując

### ✅ Eliminujemy z naszego stacka:
1. **Kontener `prefect` (server)** — zastąpiony przez Cloud
2. **Kontener `postgres` (Prefect DB)** — niepotrzebny (Cloud ma swoje)
3. **Kontener `prefect-worker`** — zastąpiony przez Cloud worker process
4. **Kontener `hasura`** — GraphQL engine dla Prefect DB (niepotrzebny)

### ✅ Zyskujemy za darmo:
1. **Hosted UI** — dostępny z każdego miejsca, nie tylko localhost
2. **5 Automations** — zastępują watchdog + quality gate
3. **Webhooks** — powiadomienia Slack/Discord/email
4. **Zero maintenance** — brak crashy postgres, brak zombie recovery
5. **7-day retention** — automatyczne czyszczenie (vs nasze ∞ = disk fills)

### ✅ Oszczędności zasobów:
- **~3GB RAM** (postgres 1G + prefect server 1G + hasura 0.5G + worker 0.5G)
- **~2 CPU cores** zarezerwowane dla tych kontenerów
- **Brak ryzyka postgres crash** (problem który właśnie naprawialiśmy!)

---

## 6. Co TRACIMY / Ryzyka

| Ryzyko | Severity | Mitigation |
|--------|----------|------------|
| 5 deployment limit | 🟡 Medium | Konsolidacja 11→5 (opisana wyżej) |
| 250 req/min API limit | 🟢 Low | Peak ~118/min, 53% margin |
| 7-day retention only | 🟡 Medium | Export ważnych run logs do naszego Grafana/DB |
| 2 users max | 🟢 Low | Solo dev + 1 viewer = OK |
| Internet dependency | 🟡 Medium | Jeśli internet padnie → flows nie startują |
| Vendor lock-in | 🟢 Low | Prefect OSS = same API, łatwy fallback |

---

## 7. Architektura Po Migracji

```
┌─────────────────────────────────────────┐
│          PREFECT CLOUD (Hobby)          │
│  ┌────────┐ ┌───────────┐ ┌──────────┐ │
│  │  UI    │ │ Scheduler │ │Automations│ │
│  │(hosted)│ │           │ │ (5 free) │ │
│  └────┬───┘ └─────┬─────┘ └────┬─────┘ │
│       │           │            │        │
│       └───────────┼────────────┘        │
│                   │ API (250/min)       │
└───────────────────┼─────────────────────┘
                    │ HTTPS
     ┌──────────────┼──────────────┐
     │    NASZ DOCKER HOST         │
     │                             │
     │  ┌─────────────────────┐    │
     │  │ prefect-worker      │    │ ← 1 custom work pool
     │  │ (polls Cloud API)   │    │
     │  └──────┬──────────────┘    │
     │         │ spawns            │
     │  ┌──────┼──────────────┐    │
     │  │ scraper-runner      │    │
     │  │ md-enrichment-runner│    │
     │  │ keyword-runner      │    │
     │  └─────────────────────┘    │
     │                             │
     │  ┌─────────────────────┐    │
     │  │ postgres-tshirt     │    │ ← ZOSTAJE (dane produktów)
     │  │ prometheus+grafana  │    │ ← ZOSTAJE (metryki)
     │  └─────────────────────┘    │
     └─────────────────────────────┘

USUNIĘTE: postgres (Prefect DB), prefect (server),
          hasura, prefect-worker (stary)
```

---

## 8. Plan Migracji (5 Kroków)

### Krok 1: Setup Prefect Cloud
- Zarejestruj konto na app.prefect.cloud
- Stwórz workspace
- Wygeneruj API key

### Krok 2: Skonfiguruj Worker
```bash
# Na Docker host:
prefect cloud login --key <API_KEY>
prefect work-pool create docker-pool --type process
prefect worker start --pool docker-pool
```

### Krok 3: Konsoliduj Deploymenty
- Merge tshirt 3→1 (multi-schedule)
- Merge orchestrator 2→1
- Merge keyword flows 2→1
- Deploy 5 skonsolidowanych deploymentów do Cloud

### Krok 4: Setup Automations
- Automation 1: Cancel stuck runs (>60min for niche-comp, >90min for others)
- Automation 2: Notify on failure (webhook → Discord)
- Automation 3: Notify on completion (keyword-pipeline)

### Krok 5: Wyłącz Self-Hosted
- Stop prefect, postgres, hasura, prefect-worker containers
- Update docker-compose.yml (remove 4 services)
- Monitor 24h
- Backup i archiwizuj stare dane

---

## 9. Porównanie Kosztów

| Element | Self-Hosted | Cloud Hobby |
|---------|------------|-------------|
| Prefect server | Docker RAM/CPU | **$0 Cloud** |
| Postgres DB | Docker RAM/CPU + crash risk | **$0 Cloud** |
| Hasura | Docker RAM/CPU | **Niepotrzebne** |
| Compute (runners) | Docker | Docker (bez zmian) |
| UI dostęp | localhost only | **Anywhere** |
| Maintenance | ~2-4h/tydzień (crashe, zombie) | **~0h** |
| **TOTAL** | ~3GB RAM + maintenance | **$0 + 0 maintenance** |

---

## 10. Rekomendacja

### ✅ MIGRUJ na Prefect Cloud Hobby

**Dlaczego TAK:**
1. Eliminuje #1 problem (postgres crashes) — zero-maintenance orchestration
2. Custom work pool UNMETERED — nasz compute nie jest limitowany
3. Automations zastępują watchdog lepiej niż nasz flow (platform-level)
4. Hosted UI z dowolnego miejsca
5. Dosłownie $0

**Jedyny blocker:** Konsolidacja 11→5 deploymentów, co jest ~4h roboty.

**Kiedy NIE migrować:**
- Gdybyśmy potrzebowali >5 deploymentów bez konsolidacji
- Gdybyśmy mieli >250 API req/min (unlikely)
- Gdybyśmy potrzebowali >7 dni retention (można eksportować)
- Gdybyśmy nie mieli stabilnego internetu
