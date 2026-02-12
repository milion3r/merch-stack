"""Flow: Quality Gate — Marvin AI analizuje jakość danych po scrapingu."""
import json
import logging
from typing import Optional
from prefect import flow, task, get_run_logger

from ..db import get_connection
from ..models_marvin import QualityAnomaly, ProductQualityReport
from ..tasks.marvin_helpers import init_marvin_model, marvin_cast_safe

logger = logging.getLogger(__name__)


@task(name="load-scrape-run")
def load_recent_scrape_run(run_id: Optional[int] = None) -> Optional[dict]:
    """Wczytaj ostatni scrape run (lub konkretny po ID)."""
    with get_connection() as conn:
        cur = conn.cursor()
        if run_id:
            cur.execute("SELECT * FROM scrape_runs WHERE id = %s", (run_id,))
        else:
            cur.execute("SELECT * FROM scrape_runs ORDER BY started_at DESC LIMIT 1")
        row = cur.fetchone()
        if not row:
            return None
        cols = [d[0] for d in cur.description]
        return dict(zip(cols, row))


@task(name="calculate-quality-metrics")
def calculate_quality_metrics(run: dict) -> dict:
    """Oblicz metryki jakości danych z DB."""
    log = get_run_logger()
    with get_connection() as conn:
        cur = conn.cursor()

        # Total products
        cur.execute("SELECT COUNT(*) FROM amazon_products")
        total = cur.fetchone()[0]

        # Products with BSR
        cur.execute("SELECT COUNT(*) FROM amazon_products WHERE bsr_overall IS NOT NULL")
        with_bsr = cur.fetchone()[0]

        # Duplicates (same title, different ASIN)
        cur.execute("""
            SELECT COUNT(*) FROM (
                SELECT title, COUNT(*) as cnt 
                FROM amazon_products 
                GROUP BY title HAVING COUNT(*) > 1
            ) dupes
        """)
        dupes = cur.fetchone()[0]

        # Products not updated in 7 days
        cur.execute("""
            SELECT COUNT(*) FROM amazon_products 
            WHERE last_updated_at < NOW() - INTERVAL '7 days'
        """)
        stale = cur.fetchone()[0]

        # Price anomalies (price = 0 or > 100 for t-shirts)
        cur.execute("""
            SELECT COUNT(*) FROM amazon_products 
            WHERE price IS NOT NULL AND (price <= 0 OR price > 100)
        """)
        bad_price = cur.fetchone()[0]

        # Recent scrape products (from this run)
        products_found = run.get("products_found", 0)

    metrics = {
        "total_products": total,
        "products_with_bsr": with_bsr,
        "bsr_coverage_pct": round(with_bsr / max(total, 1) * 100, 1),
        "duplicate_titles": dupes,
        "stale_products": stale,
        "bad_price_count": bad_price,
        "run_products_found": products_found,
        "run_status": run.get("status", "unknown"),
    }
    log.info(f"Quality metrics: {metrics}")
    return metrics


@task(name="marvin-quality-check", retries=2, retry_delay_seconds=30)
def marvin_analyze_quality(run: dict, metrics: dict) -> ProductQualityReport:
    """Marvin AI analizuje jakość danych i wykrywa anomalie."""
    log = get_run_logger()
    init_marvin_model()

    context = f"""Amazon T-shirt scraping quality report:

Scrape run: type={run.get('run_type')}, status={run.get('status')}, 
products_found={run.get('products_found',0)}, duration={run.get('duration_seconds',0)}s

Database metrics:
- Total products: {metrics['total_products']}
- Products with BSR: {metrics['products_with_bsr']} ({metrics['bsr_coverage_pct']}%)
- Duplicate titles: {metrics['duplicate_titles']}
- Stale products (>7 days old): {metrics['stale_products']}
- Bad price products: {metrics['bad_price_count']}
- This run found: {metrics['run_products_found']} products
"""

    report = marvin_cast_safe(
        context,
        target=ProductQualityReport,
        instructions=(
            "Analyze this scraping data quality. Identify anomalies (missing_bsr, duplicate, "
            "suspicious_price, stale_data). Rate overall quality as poor/fair/good/excellent. "
            "Set needs_rescrape=true if quality is poor or critical anomalies found. "
            "For each anomaly, suggest a specific action."
        ),
    )

    if report is None:
        log.warning("Marvin nie odpowiedział — generuję domyślny raport")
        report = ProductQualityReport(
            total_products=metrics["total_products"],
            products_with_bsr=metrics["products_with_bsr"],
            bsr_coverage_pct=metrics["bsr_coverage_pct"],
            overall_quality="fair" if metrics["bsr_coverage_pct"] < 50 else "good",
            reasoning="Marvin AI unavailable — fallback report",
        )

    log.info(f"Quality: {report.overall_quality}, anomalies: {len(report.anomalies)}, rescrape: {report.needs_rescrape}")
    return report


@task(name="log-quality-report")
def log_quality_to_db(run_id: int, report: ProductQualityReport) -> None:
    """Zapisz raport jakości do scrape_runs — format czytelny dla orchestratorów."""
    with get_connection() as conn:
        cur = conn.cursor()
        report_json = json.dumps({
            "quality": report.overall_quality,
            "bsr_coverage": report.bsr_coverage_pct,
            "anomaly_count": len(report.anomalies),
            "needs_rescrape": report.needs_rescrape,
            "anomalies": [a.model_dump() for a in report.anomalies[:5]],
        })
        # Format flagi tak żeby orchestrator_utils.check_quality_flag() ją znalazł
        flag = f"\n[QUALITY] needs_rescrape={str(report.needs_rescrape).lower()} {report_json}"
        cur.execute("""
            UPDATE scrape_runs 
            SET error_message = COALESCE(error_message, '') || %s
            WHERE id = %s
        """, (flag, run_id))


@flow(name="marvin-quality-gate", log_prints=True)
def marvin_quality_gate_flow(run_id: Optional[int] = None):
    """Quality gate: Marvin AI sprawdza jakość danych po scrapingu.

    1. Wczytaj ostatni scrape run
    2. Oblicz metryki jakości z DB
    3. Marvin analizuje i wykrywa anomalie
    4. Loguj raport do DB
    """
    run = load_recent_scrape_run(run_id)
    if not run:
        print("❌ Brak scrape run do analizy")
        return None

    print(f"🔍 Analizuję run #{run['id']}: {run.get('run_type')} ({run.get('status')})")

    metrics = calculate_quality_metrics(run)
    report = marvin_analyze_quality(run, metrics)

    print(f"📊 Jakość: {report.overall_quality}")
    print(f"⚠️ Anomalie: {len(report.anomalies)}")
    for a in report.anomalies:
        print(f"  - [{a.severity}] {a.anomaly_type}: {a.description[:100]}")

    if report.needs_rescrape:
        print("🔄 Wymagany rescrape!")

    log_quality_to_db(run["id"], report)
    print(f"💾 Raport zapisany do scrape_runs #{run['id']}")

    return report.model_dump()


if __name__ == "__main__":
    marvin_quality_gate_flow()
