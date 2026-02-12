"""Prefect deployment — T-Shirt Scraper schedules."""
import sys
sys.path.insert(0, '/opt/prefect/flows')

from tshirt_scraper.flows.daily_scrape import daily_scrape_flow

if __name__ == "__main__":
    # Rejestruj flow jako deployment z harmonogramem
    daily_scrape_flow.serve(
        name="tshirt-daily-4am",
        cron="0 4 * * *",
        parameters={
            "marketplaces": ["com", "co.uk"],
            "max_keywords_per_marketplace": 20,
            "max_pages_per_keyword": 3,
            "run_competition": True,
            "run_bsr": True,
        },
        tags=["tshirt", "scraper", "daily"],
    )
