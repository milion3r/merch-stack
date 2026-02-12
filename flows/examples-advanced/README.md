# Advanced Prefect Workflow Examples

**Data utworzenia**: 2025-01-10  
**Cel**: 10 zaawansowanych przykładów Prefect workflows do testowania AI agentów  
**Lokalizacja**: `/root/final-ai-stack/flows/examples-advanced/`

---

## 📚 Spis Przykładów

| # | Nazwa | Demonstrowane Koncepty | Złożoność | Use Case |
|---|-------|------------------------|-----------|----------|
| 1 | **Multi-Source Data Aggregator** | map/reduce, parallel execution, error handling, data validation | ⭐⭐⭐ | Agregacja danych z wielu API |
| 2 | **Web Scraping Pipeline** | retry with backoff, rate limiting, BeautifulSoup, caching | ⭐⭐⭐⭐ | Web scraping z rate limiting |
| 3 | **ML Training Pipeline** | data preprocessing, model training, evaluation, versioning | ⭐⭐⭐⭐ | Machine Learning workflow |
| 4 | **Database ETL** | transactions, error recovery, data validation, auditing | ⭐⭐⭐⭐ | Database ETL z transakcjami |
| 5 | **Batch File Processor** | file operations, batch processing, archiving | ⭐⭐⭐ | Przetwarzanie plików wsadowe |
| 6 | **API Monitoring** | monitoring, health checks, conditional logic, alerting | ⭐⭐⭐ | Monitoring API endpoints |
| 7 | **Dynamic Workflow Generator** | dynamic task generation, subflows, config-driven | ⭐⭐⭐⭐⭐ | Dynamiczne generowanie workflows |
| 8 | **Conditional Branching** | conditional execution, branching, different paths | ⭐⭐⭐ | Workflow z rozgałęzieniami |
| 9 | **Checkpointed Pipeline** | checkpointing, state management, recovery | ⭐⭐⭐⭐ | Pipeline z punktami kontrolnymi |
| 10 | **Multi-Stage Aggregation** | map/reduce, parallel processing, multi-stage | ⭐⭐⭐⭐⭐ | Wieloetapowa agregacja |

**Złożoność**: ⭐ = Podstawowy, ⭐⭐⭐ = Średniozaawansowany, ⭐⭐⭐⭐⭐ = Zaawansowany

---

## 🚀 Quick Start

### Uruchomienie Przykładu Lokalnie

```bash
cd /root/final-ai-stack/flows/examples-advanced

# Aktywuj venv jeśli potrzebne
source /root/invoke-venv/bin/activate

# Uruchom przykład
python 01_multi_source_aggregator.py
```

### Deploy na Prefect

```bash
# W każdym pliku odkomentuj sekcję deployment w __main__
# Następnie uruchom:
python 01_multi_source_aggregator.py
```

---

## 📖 Szczegółowe Opisy

### 1. Multi-Source Data Aggregator

**Plik**: `01_multi_source_aggregator.py`

**Demonstracja**:
- Równoległe pobieranie danych z wielu źródeł (map pattern)
- Walidacja danych z każdego źródła
- Merge wielu DataFrames (reduce pattern)
- Agregacja statystyk
- Zapis wyników

**Kluczowe Taski**:
- `fetch_from_api()` - Retry z exponential backoff
- `validate_data()` - Walidacja i czyszczenie
- `merge_dataframes()` - Łączenie źródeł
- `aggregate_statistics()` - Obliczanie metryk

**Schedule**: Codziennie 2:00 AM UTC

---

### 2. Web Scraping Pipeline

**Plik**: `02_web_scraping_pipeline.py`

**Demonstracja**:
- Web scraping z BeautifulSoup
- Rate limiting między requestami
- Caching wyników (6h)
- Deduplikacja danych
- Enrichment scraped data

**Kluczowe Taski**:
- `scrape_page()` - Cache + exponential backoff (retry 5x)
- `rate_limit_delay()` - Opóźnienie między requestami
- `filter_duplicates()` - Deduplikacja po URL
- `enrich_items()` - Wzbogacanie danych

**Schedule**: Codziennie 1:00 AM UTC

---

### 3. ML Training Pipeline

**Plik**: `03_ml_training_pipeline.py`

**Demonstracja**:
- Ładowanie danych treningowych
- Preprocessing i splitting
- Trenowanie Random Forest
- Ewaluacja modelu
- Baseline comparison
- Model versioning

**Kluczowe Taski**:
- `preprocess_data()` - Czyszczenie danych
- `train_model()` - Trenowanie RF
- `evaluate_model()` - Metryki (accuracy, F1)
- `compare_with_baseline()` - Warunek deployment
- `save_model()` - Wersjonowanie modeli

**Schedule**: Co tydzień (niedziela 3:00 AM UTC)

---

### 4. Database ETL Pipeline

**Plik**: `04_database_etl_pipeline.py`

**Demonstracja**:
- Ekstrakcja z SQL database
- Walidacja quality
- Transformacje danych
- Transakcje database (commit/rollback)
- Weryfikacja load
- Audit trail

**Kluczowe Taski**:
- `extract_from_source_db()` - SQL query extraction
- `validate_data_quality()` - Validacja kolumn
- `load_to_target_db()` - Transakcje SQL
- `verify_load()` - Post-load verification
- `create_audit_record()` - Audit logging

**Schedule**: Codziennie o północy UTC

---

### 5. Batch File Processor

**Plik**: `05_file_batch_processor.py`

**Demonstracja**:
- Discovery plików (glob pattern)
- Przetwarzanie wsadowe
- Agregacja wyników
- Archiwizacja przetworzonych plików
- Raportowanie

**Kluczowe Taski**:
- `discover_files()` - Znajdowanie plików
- `process_single_file()` - Przetwarzanie z retry
- `aggregate_results()` - Zbieranie statystyk
- `archive_processed_files()` - Archiwum z datą
- `save_processing_report()` - Raport CSV

**Schedule**: Co godzinę

---

### 6. API Monitoring Pipeline

**Plik**: `06_api_monitoring_pipeline.py`

**Demonstracja**:
- Health checks wielu endpoints
- Response time tracking
- Analiza dostępności
- Alert triggering (threshold-based)
- Metrics history

**Kluczowe Taski**:
- `check_endpoint_health()` - Health check z timeoutem
- `analyze_health_results()` - Aggregacja metryk
- `save_health_metrics()` - Historia do CSV
- `check_alert_conditions()` - Threshold logic
- `send_alert()` - Alerting (email/Slack ready)

**Schedule**: Co 5 minut (Interval)

---

### 7. Dynamic Workflow Generator

**Plik**: `07_dynamic_workflow_generator.py`

**Demonstracja**:
- Workflow z konfiguracji JSON
- Dynamiczne tworzenie tasków
- Różne typy tasków (fetch, transform, save)
- Subflows
- Dependency resolution

**Kluczowe Taski**:
- `load_workflow_config()` - Load JSON config
- `execute_dynamic_task()` - Dynamic task execution
- `dynamic_subflow()` - Subflow wrapper
- `validate_workflow_results()` - Validation
- `generate_execution_report()` - Raport wykonania

**Schedule**: Codziennie 4:00 AM UTC

**Config Format**:
```json
{
  "tasks": [
    {
      "name": "fetch_data",
      "type": "fetch_api",
      "parameters": {"url": "https://api.example.com"}
    },
    {
      "name": "transform",
      "type": "transform_data",
      "parameters": {
        "input_from": "fetch_data",
        "operation": "filter"
      }
    }
  ]
}
```

---

### 8. Conditional Branching Workflow

**Plik**: `08_conditional_branching.py`

**Demonstracja**:
- Quality assessment
- Conditional branching (high/medium/low)
- Różne ścieżki przetwarzania
- Quarantine logic
- Summary generation

**Kluczowe Taski**:
- `assess_data_quality()` - Quality tier (high/medium/low)
- `process_high_quality()` - Full processing
- `process_medium_quality()` - Standard processing
- `process_low_quality()` - Quarantine
- `generate_processing_summary()` - Raport

**Schedule**: Co godzinę

**Flow Logic**:
```
fetch_data → assess_quality → {high|medium|low} → save → summary
```

---

### 9. Data Pipeline with Checkpoints

**Plik**: `09_data_pipeline_with_checkpoints.py`

**Demonstracja**:
- Checkpoint/resume capability
- Batch processing
- State persistence (JSON)
- Recovery from failures
- Progress tracking

**Kluczowe Taski**:
- `load_checkpoint()` - Resume from checkpoint (cached 24h)
- `save_checkpoint()` - Save state
- `extract_batch()` - Batch extraction
- `transform_batch()` - Batch transformation
- `calculate_progress()` - Progress %

**Schedule**: Codziennie 2:00 AM UTC

**Use Case**: Long-running ETL that can resume after failure

---

### 10. Multi-Stage Aggregation

**Plik**: `10_multi_stage_aggregation.py`

**Demonstracja**:
- 6-stage pipeline
- Parallel data generation
- Map/reduce aggregation
- Multi-level metrics (regional → global)
- Executive summary report

**Kluczowe Taski**:
- `generate_sample_data()` - Per-region data
- `calculate_regional_metrics()` - Regional stats (parallel map)
- `aggregate_product_sales()` - Product aggregation
- `calculate_global_metrics()` - Global reduce
- `generate_executive_summary()` - Report

**Schedule**: Co tydzień (poniedziałek 5:00 AM UTC)

**Pipeline Stages**:
1. Generate regional data (parallel)
2. Calculate regional metrics (map)
3. Aggregate products
4. Calculate global metrics (reduce)
5. Save results
6. Generate executive summary

---

## 🧪 Testowanie AI Agenta

### Prompty Testowe dla AI Engineer

Użyj tych promptów do testowania generowania workflows:

```
1. "Stwórz workflow który agreguje dane z 3 API sources z retry logic"
   → Powinien wygenerować podobny do przykładu 1

2. "Stwórz web scraper który scrapuje 10 stron z rate limiting 2s"
   → Powinien wygenerować podobny do przykładu 2

3. "Stwórz ML training pipeline z validation i model versioning"
   → Powinien wygenerować podobny do przykładu 3

4. "Stwórz ETL z checkpointami który może resume after failure"
   → Powinien wygenerować podobny do przykładu 9

5. "Stwórz workflow z conditional branching based on data quality"
   → Powinien wygenerować podobny do przykładu 8
```

### Kryteria Sukcesu

AI agent powinien wygenerować workflow który:
- ✅ Ma poprawną strukturę `@task` i `@flow`
- ✅ Używa odpowiednich retry strategies
- ✅ Ma proper logging z `get_run_logger()`
- ✅ Zawiera type hints
- ✅ Ma docstrings
- ✅ Deploy z odpowiednim schedule
- ✅ Implementuje requested features

---

## 📊 Metryki Złożoności

| Przykład | Tasks | Flows | Retry Logic | Parallel | Conditional | Checkpointing | Scoring |
|----------|-------|-------|-------------|----------|-------------|---------------|---------|
| 01       | 5     | 1     | ✅          | ✅       | ❌          | ❌            | ⭐⭐⭐   |
| 02       | 7     | 1     | ✅          | ❌       | ❌          | ✅ (cache)    | ⭐⭐⭐⭐ |
| 03       | 8     | 1     | ❌          | ❌       | ✅          | ❌            | ⭐⭐⭐⭐ |
| 04       | 7     | 1     | ✅          | ❌       | ❌          | ❌            | ⭐⭐⭐⭐ |
| 05       | 5     | 1     | ✅          | ❌       | ❌          | ❌            | ⭐⭐⭐   |
| 06       | 6     | 1     | ✅          | ❌       | ✅          | ❌            | ⭐⭐⭐   |
| 07       | 6     | 2     | ❌          | ❌       | ✅          | ❌            | ⭐⭐⭐⭐⭐ |
| 08       | 7     | 1     | ❌          | ❌       | ✅          | ❌            | ⭐⭐⭐   |
| 09       | 6     | 1     | ✅          | ❌       | ❌          | ✅            | ⭐⭐⭐⭐ |
| 10       | 7     | 1     | ❌          | ✅       | ❌          | ❌            | ⭐⭐⭐⭐⭐ |

---

## 🔧 Wymagania

Wszystkie przykłady wymagają:

```bash
pip install prefect pandas numpy requests beautifulsoup4 scikit-learn joblib
```

---

## 📝 Notatki dla AI Agenta

Podczas analizy tych przykładów, zwróć uwagę na:

1. **Task Granularity** - każdy task robi jedną rzecz
2. **Error Handling** - retry strategies dla external calls
3. **Logging** - konsystentne użycie `get_run_logger()`
4. **Type Hints** - wszystkie funkcje mają type annotations
5. **Docstrings** - każdy task/flow ma dokumentację
6. **Patterns** - map/reduce, ETL, monitoring, etc.
7. **Schedules** - różne strategie schedulowania (Cron, Interval)
8. **State Management** - checkpointing, caching
9. **Conditional Logic** - branching based on data
10. **Parallel Execution** - ConcurrentTaskRunner + .map()

---

## 🎯 Mapping: Use Case → Przykład

| Use Case | Przykład | Kluczowe Features |
|----------|----------|-------------------|
| **Agregacja z wielu źródeł** | #1 | map/reduce, parallel |
| **Web scraping** | #2 | rate limiting, caching |
| **ML workflow** | #3 | training, versioning |
| **Database ETL** | #4 | transactions, audit |
| **File processing** | #5 | batch, archiving |
| **Monitoring** | #6 | health checks, alerts |
| **Dynamic workflows** | #7 | config-driven |
| **Quality-based routing** | #8 | conditional branching |
| **Long-running ETL** | #9 | checkpointing |
| **Multi-stage analytics** | #10 | map/reduce, reporting |

---

**Wykorzystaj te przykłady jako referencję podczas generowania nowych workflows!** ✅
