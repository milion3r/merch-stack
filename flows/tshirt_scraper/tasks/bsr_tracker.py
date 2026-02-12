"""Prefect tasks: BSR Daily Tracker."""
import logging
from datetime import date
from prefect import task

from ..models import BSRSnapshot
from ..openclaw_client import OpenClawClient, OpenClawError
from ..db import get_products_for_bsr_update, insert_bsr_snapshots

logger = logging.getLogger(__name__)


@task(name="snapshot-daily-bsr", retries=1, retry_delay_seconds=30)
def snapshot_daily_bsr(marketplace: str = "com", limit: int = 200) -> int:
    """Pobierz aktualny BSR dla produktów w bazie i zapisz snapshot."""
    products = get_products_for_bsr_update(marketplace, limit)
    if not products:
        logger.info(f"No products for BSR update in {marketplace}")
        return 0

    client = OpenClawClient()
    snapshots = []

    for i, p in enumerate(products):
        try:
            bsr_data = client.get_product_bsr(p["asin"], marketplace)
            if bsr_data and bsr_data.get("bsr"):
                snapshots.append(BSRSnapshot(
                    asin=p["asin"],
                    marketplace=marketplace,
                    bsr=bsr_data["bsr"],
                    snapshot_date=date.today(),
                ))
            if i > 0 and i % 10 == 0:
                logger.info(f"BSR progress: {i}/{len(products)}, snapshots: {len(snapshots)}")
        except (OpenClawError, Exception) as e:
            logger.warning(f"BSR fetch failed for {p['asin']}: {e}")
            continue

    count = insert_bsr_snapshots(snapshots)
    logger.info(f"BSR snapshot: {count} records saved for {marketplace}")
    return count


def detect_bsr_trends(asin: str, marketplace: str, days: int = 7) -> str:
    """Wykryj trendy BSR.
    
    Returns: "trending_up" | "stable" | "declining"
    """
    from ..db import get_connection

    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT bsr, snapshot_date
            FROM bsr_daily_snapshots
            WHERE asin = %s AND marketplace = %s
            ORDER BY snapshot_date DESC
            LIMIT %s
        """, (asin, marketplace, days))
        rows = cur.fetchall()

    if len(rows) < 2:
        return "stable"

    newest_bsr = rows[0][0]
    oldest_bsr = rows[-1][0]

    if oldest_bsr == 0:
        return "stable"

    change_pct = (newest_bsr - oldest_bsr) / oldest_bsr * 100

    if change_pct < -30:
        return "trending_up"  # BSR spadek = lepiej się sprzedaje
    elif change_pct > 50:
        return "declining"  # BSR wzrost = gorsza sprzedaż
    return "stable"
