"""Zombie Watchdog — auto-cancel stuck Prefect flow runs.

Queries Prefect API for RUNNING flows exceeding their time threshold.
Cancels them to free concurrency slots and prevent cascading starvation.

Designed to run every 5 minutes via Prefect deployment.
"""
import logging
import os
from datetime import datetime, timezone, timedelta

import httpx
from prefect import flow, get_run_logger

logger = logging.getLogger(__name__)

# Max allowed runtime per flow (seconds)
THRESHOLDS = {
    "oxylabs-niche-search": 3600,           # 1h
    "md-enrichment-flow": 7200,             # 2h
    "niche-competition-analyzer": 2700,     # 45min
    "keyword-pipeline": 14400,              # 4h
    "keyword-research-flow": 7200,          # 2h
    "keyword-bs-check-flow": 1800,          # 30min
    "keyword-snowball-flow": 1800,          # 30min
}

DEFAULT_THRESHOLD = 7200  # 2h for any unlisted flow

PREFECT_API = os.environ.get("PREFECT_API_URL", "http://localhost:4200/api")


def _get_flow_names(client: httpx.Client) -> dict:
    """Build flow_id → flow_name mapping."""
    resp = client.post(f"{PREFECT_API}/flows/filter", json={})
    resp.raise_for_status()
    return {f["id"]: f["name"] for f in resp.json()}


def _get_running_runs(client: httpx.Client) -> list:
    """Get all RUNNING/PENDING flow runs."""
    resp = client.post(
        f"{PREFECT_API}/flow_runs/filter",
        json={
            "flow_runs": {
                "state": {"type": {"any_": ["RUNNING", "PENDING"]}}
            },
            "limit": 100,
        },
    )
    resp.raise_for_status()
    return resp.json()


def _cancel_run(client: httpx.Client, run_id: str, reason: str, log=None) -> bool:
    """Cancel a flow run by setting state to CANCELLING.

    Prefect returns 200 (no change) or 201 (state accepted).
    """
    resp = client.post(
        f"{PREFECT_API}/flow_runs/{run_id}/set_state",
        json={
            "state": {
                "type": "CANCELLING",
                "message": reason,
            },
            "force": True,
        },
    )
    if resp.status_code in (200, 201):
        return True
    if log:
        log.error(f"  Unexpected status {resp.status_code}: {resp.text[:200]}")
    return False


@flow(name="zombie-watchdog", timeout_seconds=120, log_prints=True)
def zombie_watchdog_flow():
    """Detect and cancel zombie flow runs exceeding time thresholds."""
    log = get_run_logger()
    now = datetime.now(timezone.utc)

    with httpx.Client(timeout=30) as client:
        flow_names = _get_flow_names(client)
        running = _get_running_runs(client)

    log.info(f"Watchdog check: {len(running)} runs in RUNNING/PENDING state")

    zombies = []
    for run in running:
        flow_name = flow_names.get(run["flow_id"], "unknown")

        # Skip ourselves
        if flow_name == "zombie-watchdog":
            continue

        start_time = run.get("start_time")
        if not start_time:
            # PENDING with no start — check expected_start_time
            expected = run.get("expected_start_time")
            if expected:
                expected_dt = datetime.fromisoformat(expected.replace("Z", "+00:00"))
                pending_age = (now - expected_dt).total_seconds()
                if pending_age > 1800:  # 30min stuck in PENDING
                    zombies.append({
                        "id": run["id"],
                        "name": run.get("name", "?"),
                        "flow": flow_name,
                        "age_s": int(pending_age),
                        "reason": f"Stuck in PENDING for {int(pending_age/60)}min",
                    })
            continue

        start_dt = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
        age_s = (now - start_dt).total_seconds()
        threshold = THRESHOLDS.get(flow_name, DEFAULT_THRESHOLD)

        if age_s > threshold:
            zombies.append({
                "id": run["id"],
                "name": run.get("name", "?"),
                "flow": flow_name,
                "age_s": int(age_s),
                "reason": f"Running {int(age_s/60)}min > threshold {int(threshold/60)}min",
            })

    if not zombies:
        log.info("✅ No zombies detected — all runs healthy")
        return {"zombies_found": 0, "cancelled": 0}

    log.warning(f"🧟 Found {len(zombies)} zombie runs!")

    cancelled = 0
    with httpx.Client(timeout=30) as client:
        for z in zombies:
            msg = f"Zombie watchdog: {z['reason']} ({z['flow']})"
            log.warning(f"  Cancelling {z['flow']} '{z['name']}' — {z['reason']}")
            if _cancel_run(client, z["id"], msg, log=log):
                cancelled += 1
                log.info(f"  ✅ Cancelled {z['id']}")
            else:
                log.error(f"  ❌ Failed to cancel {z['id']}")

    log.info(f"Watchdog complete: {cancelled}/{len(zombies)} zombies cancelled")
    return {"zombies_found": len(zombies), "cancelled": cancelled}


if __name__ == "__main__":
    zombie_watchdog_flow()
