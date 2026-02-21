"""Prefect Cloud Runner — serves local flows with CockroachDB backend.

Connects to Prefect Cloud for orchestration, runs flows locally,
uses CockroachDB as the database backend.

Usage:
    python cloud_runner.py
"""
import os
import sys
import urllib.request
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("cloud-runner")

# ─── CockroachDB connection (replaces local postgres) ───
os.environ["TSHIRT_DB_HOST"] = "muted-owl-12761.jxf.cockroachlabs.cloud"
os.environ["TSHIRT_DB_PORT"] = "26257"
os.environ["TSHIRT_DB_NAME"] = "defaultdb"
os.environ["TSHIRT_DB_USER"] = "prefect"
os.environ["TSHIRT_DB_PASSWORD"] = "w_Pe0Bz_KHI7eF4GXasZ4g"

# SSL for CockroachDB — psycopg2/libpq respects these env vars
CERT_PATH = os.path.join(os.path.expanduser("~"), ".postgresql", "root.crt")
os.makedirs(os.path.dirname(CERT_PATH), exist_ok=True)

if not os.path.exists(CERT_PATH):
    logger.info("Downloading CockroachDB CA cert...")
    urllib.request.urlretrieve(
        "https://cockroachlabs.cloud/clusters/feb4aca4-2e34-4c2f-8cba-6bcd643c3928/cert",
        CERT_PATH,
    )
    logger.info(f"CA cert saved to {CERT_PATH}")

os.environ["PGSSLMODE"] = "verify-full"
os.environ["PGSSLROOTCERT"] = CERT_PATH

# ─── RapidAPI keys ───
os.environ["RAPIDAPI_HOST"] = "amazon-data-scraper-api3.p.rapidapi.com"
os.environ["RAPIDAPI_KEYS"] = (
    "4a90dc555amsh525b754db34d433p1ff4fdjsnbc41c8d60e51,"
    "a103bf929amshdbcba59430fcbd4p193111jsn7d48bdbd5149,"
    "37a881405emshadc4ebcb5fa8bcep14703ajsnbf5029a07c93,"
    "dc78facff1mshcff474f283afde9p1434d9jsn250f8532ac85,"
    "7cd07b084bmshea3ea3e324354b4p14780ajsn38fabd9aa571,"
    "4f56e26d6dmsh6fbdd5bb4e949cbp1d203bjsn91ec21e6e5a7,"
    "25f529179fmshdcfce57e56ae901p1f6e3djsnbdb03e3a43d1,"
    "c2224d46f4msh00ec4dc44b83aa4p1eeb2bjsn61fb4992de64"
)
os.environ["RAPIDAPI_KEYS_DEV"] = (
    "a89eeaf0camshf2dbbb9d7b18967p10f31bjsne60ec849aa6c,"
    "427dbd3e98msh9b6af9c8a07366bp1432bcjsn912ba617319e,"
    "006ccccfe6msh200a080f013e96fp1365eajsnb33f3d921a3b,"
    "2bd01675f3msh77d4c28eda48045p142933jsnea6cbaa77bcc"
)

# ─── Prefect Cloud ───
os.environ["PREFECT_API_KEY"] = "pnu_xhS0AM5h4VSLnedvuuHnSZzRzZCXJh1hkARa"
os.environ["PREFECT_API_URL"] = "https://api.prefect.cloud/api/accounts/21f0d5f0-133a-48b2-b34a-49ff77966767/workspaces/ad05a2b8-c606-413c-a867-260651c4490f"

# ─── Add flows to path ───
FLOWS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, FLOWS_DIR)

# ─── Import flows ───
from scrapers.md_enrichment_flow import md_enrichment_flow
from scrapers.niche_search_flow import niche_search_flow
from scrapers.niche_competition_flow import niche_competition_flow

from prefect import serve

def main():
    logger.info("Starting Prefect Cloud Runner...")
    logger.info(f"  DB: {os.environ['TSHIRT_DB_HOST']}:{os.environ['TSHIRT_DB_PORT']}/{os.environ['TSHIRT_DB_NAME']}")
    logger.info(f"  API: {os.environ['PREFECT_API_URL'][:60]}...")
    logger.info(f"  SSL: {os.environ['PGSSLMODE']}")
    
    # Test DB connection first
    import psycopg2
    try:
        conn = psycopg2.connect(
            host=os.environ["TSHIRT_DB_HOST"],
            port=int(os.environ["TSHIRT_DB_PORT"]),
            dbname=os.environ["TSHIRT_DB_NAME"],
            user=os.environ["TSHIRT_DB_USER"],
            password=os.environ["TSHIRT_DB_PASSWORD"],
            sslmode=os.environ["PGSSLMODE"],
            sslrootcert=os.environ["PGSSLROOTCERT"],
        )
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM keyword_research_stats")
        count = cur.fetchone()[0]
        conn.close()
        logger.info(f"  DB test OK: {count} keywords in keyword_research_stats")
    except Exception as e:
        logger.error(f"  DB connection FAILED: {e}")
        sys.exit(1)
    
    # Serve deployments — local execution, Cloud orchestration
    serve(
        md_enrichment_flow.to_deployment(
            name="cloud-enrichment",
            cron="0 */4 * * *",
            tags=["cloud", "enrichment"],
        ),
        niche_search_flow.to_deployment(
            name="cloud-niche-search",
            cron="0 */6 * * *",
            tags=["cloud", "niche-search"],
        ),
        niche_competition_flow.to_deployment(
            name="cloud-competition",
            cron="0 */8 * * *",
            tags=["cloud", "competition"],
        ),
    )

if __name__ == "__main__":
    main()
