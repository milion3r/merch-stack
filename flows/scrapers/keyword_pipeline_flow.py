"""Keyword Pipeline Flow — parent Prefect flow wrapping the 3-phase keyword cycle.

Phases:
  1. BS-check: Quick check queued keywords (1 API call each)
  2. Research: Full keyword research for approved keywords (5 API calls each)
  3. Snowball: Extract new keywords from top-selling product titles (DB only)
  4. Trigger: Auto-trigger md-enrichment deployment for new products

Designed to run as a Prefect deployment with cron scheduling.
Replaces the while-True loop in continuous_keyword_research.py.
"""
import logging
from typing import Optional

from prefect import flow, get_run_logger

from scrapers.keyword_research_flow import keyword_bs_check_flow, keyword_research_flow
from scrapers.keyword_snowball_flow import keyword_snowball_flow
from scrapers.keyword_research_db import update_workflow_progress
from scrapers.workflow_settings import get_setting_int, init_settings_table, init_search_profiles_tables

logger = logging.getLogger(__name__)


@flow(
    name="keyword-pipeline",
    log_prints=True,
    timeout_seconds=14400,
    retries=1,
    retry_delay_seconds=60,
)
def keyword_pipeline_flow(test_mode: bool = False, test_keyword: str = "") -> dict:
    """Run one complete keyword research cycle: bs-check → research → snowball.

    Args:
        test_mode: If True, process only test_keyword and return detailed log.
        test_keyword: Keyword to use in test mode.
    """
    log = get_run_logger()
    log.info("=" * 60)
    log.info("KEYWORD PIPELINE — Starting cycle")
    log.info("=" * 60)

    init_settings_table()
    init_search_profiles_tables()

    result = {
        "bs_check": {},
        "research": {},
        "snowball": {},
        "quota_remaining": None,
    }

    # Phase 1: BS-check
    log.info("Phase 1: BS-check queued keywords")
    try:
        bs_result = keyword_bs_check_flow()
        result["bs_check"] = bs_result
        log.info(
            f"BS-check: checked={bs_result.get('checked', 0)} "
            f"auto={bs_result.get('auto_approved', 0)} "
            f"pending={bs_result.get('pending', 0)}"
        )
    except Exception as e:
        log.error(f"BS-check failed: {e}")
        result["bs_check"] = {"error": str(e)}

    # Phase 2: Full research
    log.info("Phase 2: Full keyword research")
    try:
        if test_mode and test_keyword:
            research_result = keyword_research_flow(keywords=[test_keyword])
        else:
            research_result = keyword_research_flow()
        result["research"] = research_result
        quota = research_result.get("quota_remaining", {})
        result["quota_remaining"] = quota
        monthly_rem = quota.get("monthly_remaining")
        log.info(
            f"Research: calls={research_result.get('total_api_calls', 0)} "
            f"saved={research_result.get('total_products_saved', 0)} "
            f"quota={monthly_rem}"
        )
    except Exception as e:
        log.error(f"Research failed: {e}")
        result["research"] = {"error": str(e)}
        update_workflow_progress("keyword_research", status="sleeping",
                                 current_step="error", current_keyword=None)

    # Phase 3: Snowball
    log.info("Phase 3: Snowball keyword extraction")
    try:
        snow_result = keyword_snowball_flow()
        result["snowball"] = snow_result
        log.info(f"Snowball: {snow_result.get('total_added', 0)} new keywords queued")
    except Exception as e:
        log.warning(f"Snowball failed (non-critical): {e}")
        result["snowball"] = {"error": str(e)}

    # Quota check
    if result["quota_remaining"]:
        monthly_rem = result["quota_remaining"].get("monthly_remaining")
        if monthly_rem is not None:
            min_quota = get_setting_int("min_quota_to_continue", 500)
            if monthly_rem < min_quota:
                log.warning(f"⚠️ QUOTA LOW: {monthly_rem} < {min_quota}")
                result["quota_warning"] = True

    # Auto-trigger md-enrichment if research produced new products
    products_saved = result.get("research", {}).get("total_products_saved", 0)
    if products_saved > 0:
        try:
            from prefect.deployments import run_deployment
            log.info(f"🚀 Triggering md-enrichment for {products_saved} new products...")
            md_run = run_deployment(
                name="md-enrichment-flow/md-enrichment",
                timeout=0,
                as_subflow=False,
            )
            log.info(f"🚀 md-enrichment triggered (run={md_run.id})")
            result["md_enrichment_triggered"] = str(md_run.id)
        except Exception as e:
            log.warning(f"Failed to auto-trigger md-enrichment: {e}")

    log.info("=" * 60)
    log.info("KEYWORD PIPELINE — Cycle complete")
    log.info("=" * 60)

    update_workflow_progress("keyword_research", status="sleeping",
                             current_step="done", current_keyword=None)

    return result
