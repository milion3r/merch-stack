"""Register Oxylabs scraping deployments with Prefect.

Run inside the worker container:
  python -m scrapers.deploy
"""
from prefect.deployments import Deployment
from prefect.server.schemas.schedules import CronSchedule

from .niche_search_flow import niche_search_flow
from .enrichment_flow import enrichment_flow


def deploy_all():
    # Niche search — daily at 03:00 UTC
    Deployment.build_from_flow(
        flow=niche_search_flow,
        name="daily-niche-search",
        work_pool_name="default-agent-pool",
        schedule=CronSchedule(cron="0 3 * * *", timezone="UTC"),
        parameters={
            "expand": True,
            "max_expand": 5,
            "skip_competition": False,
        },
        tags=["oxylabs", "scraping", "daily"],
    ).apply()
    print("✓ Deployed: daily-niche-search (03:00 UTC)")

    # Enrichment — daily at 05:00 UTC (after search completes)
    Deployment.build_from_flow(
        flow=enrichment_flow,
        name="daily-enrichment",
        work_pool_name="default-agent-pool",
        schedule=CronSchedule(cron="0 5 * * *", timezone="UTC"),
        parameters={
            "batch_size": 50,
        },
        tags=["oxylabs", "enrichment", "daily"],
    ).apply()
    print("✓ Deployed: daily-enrichment (05:00 UTC)")

    # Quick test run — no schedule, manual trigger only
    Deployment.build_from_flow(
        flow=niche_search_flow,
        name="test-single-keyword",
        work_pool_name="default-agent-pool",
        parameters={
            "keywords": ["funny cat t-shirt"],
            "expand": False,
            "skip_competition": False,
        },
        tags=["oxylabs", "test"],
    ).apply()
    print("✓ Deployed: test-single-keyword (manual only)")


if __name__ == "__main__":
    deploy_all()
