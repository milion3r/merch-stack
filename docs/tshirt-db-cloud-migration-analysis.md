# Analiza Migracji tshirt_db → Cloud PostgreSQL

## Stan Aktualny

```
Database: tshirt_db
Size:     928 MB (total)
Tables:   31
Rows:     ~516k (aktywne)
```

### Top tabele (>99% rozmiaru):

| Tabela | Rozmiar | Wiersze | Uwagi |
|--------|---------|---------|-------|
| **keyword_research_products** | **627 MB** | 491k | 🔴 MONSTER — 68% całej DB |
| md_product_history | 140 MB | 0 | 💀 Puste! Bloat do odzyskania |
| keyword_research_stats | 106 MB | 11k | 📊 ~10 KB/wiersz (dużo indeksów) |
| keyword_products_enriched | 21 MB | 0 | 💀 Puste |
| amazon_products | 11 MB | 6.5k | ✅ Normalne |
| niche_competition_products | 6 MB | 0 | 💀 Puste |
| Pozostałe 25 tabel | ~17 MB | ~6.5k | ✅ Drobne |

### Optymalizacja możliwa:

| Operacja | Oszczędność |
|----------|------------|
| VACUUM FULL empty tables (md_product_history etc.) | **~173 MB** |
| Dead tuples cleanup (keyword_research_products) | **~103 MB** |
| **RAZEM po optymalizacji** | **~652 MB** |

---

## Porównanie Darmowych Providerów

| Provider | Free Storage | PG Compatible | Inactivity Pause | Multi-projekt | Verdict |
|----------|-------------|---------------|-------------------|---------------|---------|
| **Supabase** | 500 MB | ✅ Native PG | 7 dni → pause | 2/konto | ⚠️ Za mały (nawet po vacuum) |
| **Neon** | 512 MB | ✅ Native PG | 5 min auto-suspend | 1 | ⚠️ Za mały |
| **Aiven** | 1 GB | ✅ Native PG | ❌ Bez pause! | 1 | 🟡 Ciasno ale możliwe |
| **CockroachDB** | **5 GB** | ✅ PG wire | ❌ Bez pause | 1 cluster | ✅ **IDEALNY** |
| **Nhost** | 1 GB | ✅ Native PG | 7 dni → pause | 1 | 🟡 Ciasno |
| **TigerData** | 2×750 MB | ✅ Native PG | ❌ Bez pause | 2 | 🟡 Opcja split |

---

## 🏆 REKOMENDACJA: 3 Strategie (od najlepszej)

### Strategia A: CockroachDB Serverless Free ⭐ BEST

**5 GB za darmo** — mieści naszą DB 3× z zapasem!

| Cecha | Wartość |
|-------|--------|
| Storage | 5 GB (nasza DB = 928 MB → po vacuum ~650 MB) |
| Compute | 50M Request Units/mo |
| Connections | Unlimited (pooled) |
| PG compatible | ✅ Wire protocol (psycopg2 działa) |
| Always-on | ✅ Nie pauzuje |
| Regiony | AWS us-east-1, eu-central-1 |
| Backup | Automatyczny |

**Pros:**
- Mieści się natychmiast bez żadnej optymalizacji
- Wire-compatible z PG (nasz kod z psycopg2/asyncpg działa)
- Nie pauzuje po inactivity
- 5 GB daje miejsce na wzrost (→ ~1.5 GB za pół roku)
- Distributed (auto-replication)

**Cons:**
- Nie jest "pure PostgreSQL" — niektóre PG-specifics mogą nie działać:
  - ❌ Brak `LISTEN/NOTIFY` 
  - ❌ Ograniczenia z `ALTER TABLE` na dużych tabelach
  - ⚠️ Brak `pg_trgm`, `pg_stat_statements`
  - ⚠️ Wolniejsze COUNT(*) na dużych tabelach
- Wymaga testowania naszych queries

**Migration effort:** 🟡 Medium (pg_dump → import, test queries)

---

### Strategia B: Supabase Free z Data Tiering ⭐ GOOD

Supabase (500 MB) + archiwum w Supabase Storage / Cloudflare R2.

**Architektura Hot/Cold:**
```
┌─────────────────────────────┐
│    SUPABASE FREE (500 MB)   │
│                             │
│  Hot data:                  │
│  - keyword_research_products│
│    (last 7 days, ~150 MB)   │
│  - amazon_products (11 MB)  │
│  - keyword_queue (0.6 MB)   │
│  - All other tables (~30 MB)│
│  ─────────────────────────  │
│  TOTAL: ~200 MB (40% used)  │
└──────────────┬──────────────┘
               │ weekly archive job
┌──────────────▼──────────────┐
│  CLOUDFLARE R2 (10 GB free) │
│  Cold archive:              │
│  - keyword_research_products│
│    (older than 7 days)      │
│  - Format: Parquet/CSV.gz   │
│  - Retention: 90 days       │
└─────────────────────────────┘
```

**Wymaga:**
- Cron job archiwujący stare dane (Prefect flow)
- Pruning policy na keyword_research_products
- Restore mechanism jeśli potrzebujemy stare dane

**Pros:**
- Pure PostgreSQL (zero compatibility issues)
- Supabase extras: Auth, Realtime, Edge Functions
- REST API (PostgREST) gratis — frontend może czytać bez backendu

**Cons:**
- Wymaga nowego flow do archiwizacji
- 7-day inactivity pause (ale nasze flows piszą co 15 min → nigdy nie spauzuje)
- 500 MB ciasne jeśli keyword_research_products rośnie szybko

**Migration effort:** 🟠 Medium-High (vacuum, pruning flow, archive setup)

---

### Strategia C: Multi-Account Supabase (jak Prefect) 

Rozbij DB na 2+ Supabase projekty:

| Projekt | Konto | Zawartość | Est. Size |
|---------|-------|-----------|-----------|
| `tshirt-keywords` | Account 1 | keyword_research_products, keyword_research_stats, keyword_queue, keyword_competition | ~400 MB* |
| `tshirt-products` | Account 2 | amazon_products, bsr_daily_snapshots, niche_*, products, md_*, filters | ~50 MB |

*Po VACUUM FULL + dead tuple cleanup

**Pros:**
- Pure PostgreSQL × 2
- 1 GB łączne (2 × 500 MB)

**Cons:**
- ⚠️ **Brak cross-database JOINs** — kod musi robić 2 połączenia
- Większa złożoność connection management
- Logicznie powiązane dane w osobnych DB

**Migration effort:** 🔴 High (refactor connection layer, split queries)

---

## Analiza: Co Jeszcze Musi Zostać na Docker?

Nawet z tshirt_db w chmurze, zostają:

| Komponent | Dlaczego nie może iść do Cloud | Alternatywa Cloud |
|-----------|-------------------------------|-------------------|
| **Docker runners** (compute) | Wykonują flows, potrzebują API keys, pip packages | Prefect Cloud Serverless (ale 500 min/mo limit) |
| **md-parser** (port 8091) | Custom Python service, nie jest flow | Cloudflare Workers / Fly.io free |
| **pyinvoke-api** | Custom REST API | Cloudflare Workers / Fly.io free |
| **prometheus** | Metrics scraping z Docker | Grafana Cloud Free (50 GB logs) |
| **grafana** | Dashboards | Grafana Cloud Free (3 users) |

### 🌐 "Full Online" Architecture:

```
╔════════════════════════════════════════════════════════╗
║                    100% CLOUD                          ║
║                                                        ║
║  Prefect Cloud (8× Hobby)                              ║
║  ├── Scheduling, UI, Automations                       ║
║  └── 40 deployments, 40 automations                    ║
║                                                        ║
║  CockroachDB Serverless (Free, 5 GB)                   ║
║  └── tshirt_db (wszystkie 31 tabel)                    ║
║                                                        ║
║  Grafana Cloud (Free)                                  ║
║  └── Dashboards + 50 GB logs                           ║
║                                                        ║
║  Cloudflare Workers (Free, 100k req/day)               ║
║  ├── md-parser API                                     ║
║  └── pyinvoke API                                      ║
║                                                        ║
╠════════════════════════════════════════════════════════╣
║              DOCKER HOST (ONLY COMPUTE)                ║
║                                                        ║
║  ┌──────────────────────────────────────┐              ║
║  │  Docker Runners (4 containers)       │              ║
║  │  • Poll Prefect Cloud for jobs       │              ║
║  │  • Connect to CockroachDB via SSL    │              ║
║  │  • Execute flows locally             │              ║
║  │  • Push logs to Grafana Cloud        │              ║
║  └──────────────────────────────────────┘              ║
║                                                        ║
║  💡 ONLY compute stays local                           ║
║  💡 Zero state on Docker (all in Cloud)                ║
║  💡 Docker host = disposable, rebuildable              ║
╚════════════════════════════════════════════════════════╝
```

---

## Szacunek Kosztów: Full Online

| Serwis | Plan | Koszt |
|--------|------|-------|
| Prefect Cloud | 8× Hobby | **$0** |
| CockroachDB | Free (5 GB) | **$0** |
| Grafana Cloud | Free (3 users) | **$0** |
| Cloudflare Workers | Free (100k/day) | **$0** |
| Cloudflare R2 | Free (10 GB) | **$0** |
| Docker runners | Own hardware | **$0** (already running) |
| **TOTAL** | | **$0/mo** |

### Porównanie z obecnym self-hosted:

| Metryka | Self-Hosted | Full Cloud |
|---------|------------|------------|
| Kontenery Docker | 14 | **4** (only runners) |
| RAM używane | ~8 GB | **~2 GB** (runners only) |
| Maintenance/tydzień | ~2-4h | **~0h** |
| Ryzyko postgres crash | 🔴 HIGH | **🟢 ZERO** |
| Dostęp z zewnątrz | ❌ localhost | **✅ Anywhere** |
| Backup danych | ❌ Manual | **✅ Auto** |
| Koszt/miesiąc | $0 (ale czas!) | **$0** |

---

## Rekomendacja Końcowa

### 🥇 Strategia A (CockroachDB) → Start tu

1. **Tydzień 1:** VACUUM FULL na tshirt_db, export pg_dump
2. **Tydzień 1:** Import do CockroachDB Serverless, test queries
3. **Tydzień 2:** Przełącz TSHIRT_DB_HOST na CockroachDB endpoint
4. **Tydzień 2:** Monitor 48h, sprawdź compatibility
5. **Tydzień 3:** Migruj Prefect → Cloud (8 kont)
6. **Tydzień 4:** Wyłącz stare kontenery, full online!

### Fallback jeśli CockroachDB nie działa:
→ Strategia B (Supabase + VACUUM + archive flow)

### Jedyne co MUSI zostać na Docker:
**4 runner containers** (compute) — ale zero state, zero DB, łatwe do odbudowy.
