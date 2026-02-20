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
from scrapers.workflow_settings import init_settings_table

WORK_POOL = "default-pool"
WATCHDOG_POOL = "watchdog-pool"
FLOWS_DIR = "/opt/prefect/flows/"


def deploy():
    init_settings_table()

    print("Deploying with cron schedules")
    print(f"Work pool: {WORK_POOL}")
    print("Deployments will be ACTIVE after deploy.\n")

    # Keyword pipeline — cron every 4 hours (cycle takes 1-3h with 800+ keywords)
    # concurrency_limit=1 prevents overlapping runs
    kw_flow = flow.from_source(
        source=FLOWS_DIR,
        entrypoint="scrapers/keyword_pipeline_flow.py:keyword_pipeline_flow",
    )
    kw_flow.deploy(
        name="keyword-pipeline",
        work_pool_name=WORK_POOL,
        cron="0 */4 * * *",
        tags=["keyword", "pipeline"],
        paused=False,
        concurrency_limit=1,
        parameters={},
        ignore_warnings=True,
    )
    print("✅ Deployed: keyword-pipeline (ACTIVE, cron every 4h, concurrency=1)")

    # MD enrichment — cron every 15 min (exits fast if no BKW to process)
    # Also auto-triggered by keyword-pipeline after saving new products
    md_flow = flow.from_source(
        source=FLOWS_DIR,
        entrypoint="scrapers/md_enrichment_flow.py:md_enrichment_flow",
    )
    md_flow.deploy(
        name="md-enrichment",
        work_pool_name=WORK_POOL,
        cron="*/15 * * * *",
        tags=["enrichment", "md"],
        paused=False,
        concurrency_limit=1,
        parameters={},
        ignore_warnings=True,
    )
    print("✅ Deployed: md-enrichment (ACTIVE, cron/15min + event trigger, concurrency=1)")

    # Niche competition analyzer — cron every 6 hours
    # AI-powered: Marvin extracts keywords, classifies competition, detects merch
    niche_flow = flow.from_source(
        source=FLOWS_DIR,
        entrypoint="scrapers/niche_competition_flow.py:niche_competition_flow",
    )
    niche_flow.deploy(
        name="niche-competition",
        work_pool_name=WORK_POOL,
        cron="*/10 * * * *",
        tags=["niche", "competition", "ai"],
        paused=False,
        concurrency_limit=3,
        parameters={"batch_size": 8, "search_pages": 3},
        ignore_warnings=True,
    )
    print("✅ Deployed: niche-competition (ACTIVE, cron every 10min, concurrency=3, batch=8)")

    # Zombie watchdog — cron every 5 minutes on dedicated pool
    # Dedicated pool prevents zombie starvation (zombies can't block watchdog)
    wd_flow = flow.from_source(
        source=FLOWS_DIR,
        entrypoint="scrapers/zombie_watchdog_flow.py:zombie_watchdog_flow",
    )
    wd_flow.deploy(
        name="zombie-watchdog",
        work_pool_name=WATCHDOG_POOL,
        cron="*/5 * * * *",
        tags=["watchdog", "system"],
        paused=False,
        concurrency_limit=1,
        parameters={},
        ignore_warnings=True,
    )
    print(f"✅ Deployed: zombie-watchdog (ACTIVE, cron/5min, pool={WATCHDOG_POOL}, concurrency=1)")

    print("\nActivate via Prefect UI or CLI:")
    print("  prefect deployment resume 'keyword-pipeline/keyword-pipeline'")
    print("  prefect deployment resume 'md-enrichment-flow/md-enrichment'")
    print("  prefect deployment resume 'niche-competition-analyzer/niche-competition'")


if __name__ == "__main__":
    deploy()
