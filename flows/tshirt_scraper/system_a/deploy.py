#!/usr/bin/env python3
"""
Deployment script for System A.

Deploys the master orchestrator flow to Prefect.
"""

import asyncio
from prefect import flow
from prefect.deployments import Deployment
from prefect.server.schemas.schedules import CronSchedule


async def deploy_system_a():
    """Deploy System A to Prefect."""
    print("="*60)
    print("Deploying System A to Prefect")
    print("="*60)
    
    from tshirt_scraper.system_a.flows.master_orchestrator import master_orchestrator_flow
    
    # Create deployment
    deployment = await Deployment.build_from_flow(
        flow=master_orchestrator_flow,
        name="system-a-24x7-production",
        version="1.0.0",
        tags=["system-a", "scraper", "production", "24x7"],
        description=(
            "System A: Amazon Merch-on-Demand T-shirt scraper with self-healing. "
            "Runs 24/7 with circuit breaker, distributed locking, and trademark checking."
        ),
        parameters={},
        work_pool_name="default-agent-pool",
        schedule=CronSchedule(cron="0 * * * *", timezone="UTC"),  # Every hour
    )
    
    # Apply deployment
    deployment_id = await deployment.apply()
    
    print(f"\n✅ Deployment created: {deployment_id}")
    print("\nDeployment details:")
    print(f"  Name: {deployment.name}")
    print(f"  Version: {deployment.version}")
    print(f"  Schedule: Every hour (on the hour)")
    print(f"  Tags: {', '.join(deployment.tags)}")
    print("\nTo run manually:")
    print(f"  prefect deployment run 'System A: Master Orchestrator/system-a-24x7-production'")
    print("\nTo view in UI:")
    print("  http://localhost:4200/deployments")
    print("="*60)


async def deploy_single_run():
    """Deploy single-run version (for testing)."""
    print("\n" + "="*60)
    print("Deploying System A (single-run) to Prefect")
    print("="*60)
    
    from tshirt_scraper.system_a.flows.master_orchestrator import master_orchestrator_flow
    
    deployment = await Deployment.build_from_flow(
        flow=master_orchestrator_flow,
        name="system-a-single-run",
        version="1.0.0",
        tags=["system-a", "scraper", "testing", "single-run"],
        description="System A single-run mode for testing (no 24/7 loop)",
        parameters={},
        work_pool_name="default-agent-pool",
        schedule=None,  # No schedule, manual trigger only
    )
    
    deployment_id = await deployment.apply()
    
    print(f"\n✅ Deployment created: {deployment_id}")
    print("\nTo run:")
    print(f"  prefect deployment run 'System A: Master Orchestrator/system-a-single-run'")
    print("="*60)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1 and sys.argv[1] == "single":
        asyncio.run(deploy_single_run())
    else:
        asyncio.run(deploy_system_a())
