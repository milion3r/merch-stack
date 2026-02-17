#!/usr/bin/env python3
"""Register all flow deployments with Prefect.

Run inside the worker container:
  python /opt/prefect/flows/deploy_all.py

Creates deployments in PAUSED state — activate manually after verification.
Uses from_source + .deploy() with process work pool.
"""
import sys
sys.path.insert(0, "/opt/prefect/flows")

from prefect import flow
from scrapers.workflow_settings import get_setting_int, init_settings_table

WORK_POOL = "default-pool"
FLOWS_DIR = "/opt/prefect/flows/"


def deploy():
    init_settings_table()

    keyword_pause = get_setting_int("keyword_pause_seconds", 120)
    enrichment_pause = get_setting_int("enrichment_pause_seconds", 180)

    print(f"Deploying with intervals: keyword={keyword_pause}s, enrichment={enrichment_pause}s")
    print(f"Work pool: {WORK_POOL}")
    print("Deployments will be PAUSED — activate manually.\n")

    # Keyword pipeline
    kw_flow = flow.from_source(
        source=FLOWS_DIR,
        entrypoint="scrapers/keyword_pipeline_flow.py:keyword_pipeline_flow",
    )
    kw_flow.deploy(
        name="keyword-pipeline",
        work_pool_name=WORK_POOL,
        interval=keyword_pause,
        tags=["keyword", "pipeline"],
        paused=True,
        parameters={},
        ignore_warnings=True,
    )
    print("✅ Deployed: keyword-pipeline (PAUSED)")

    # MD enrichment
    md_flow = flow.from_source(
        source=FLOWS_DIR,
        entrypoint="scrapers/md_enrichment_flow.py:md_enrichment_flow",
    )
    md_flow.deploy(
        name="md-enrichment",
        work_pool_name=WORK_POOL,
        interval=enrichment_pause,
        tags=["enrichment", "md"],
        paused=True,
        parameters={},
        ignore_warnings=True,
    )
    print("✅ Deployed: md-enrichment (PAUSED)")

    print("\nActivate via Prefect UI or CLI:")
    print("  prefect deployment resume 'keyword-pipeline/keyword-pipeline'")
    print("  prefect deployment resume 'md-enrichment-flow/md-enrichment'")


if __name__ == "__main__":
    deploy()
