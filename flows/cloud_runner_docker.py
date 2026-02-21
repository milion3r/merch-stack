"""Prefect Cloud Runner (Docker version).

Serves flows locally inside Docker, orchestrated by Prefect Cloud,
using CockroachDB as the database backend.

All config comes from environment variables set in docker-compose.yml.
Compatible with Cloud Run (serves health check on PORT).
"""
import os
import sys
import urllib.request
import logging
import time
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("cloud-runner")

# Cloud Run health check — tiny HTTP server on PORT env var
class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")
    def log_message(self, *args):
        pass  # suppress access logs

def _start_health_server():
    port = int(os.environ.get("PORT", "8080"))
    server = HTTPServer(("0.0.0.0", port), _HealthHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    logger.info(f"Health check server on port {port}")

# Download CockroachDB CA cert if not present
CERT_PATH = os.environ.get("PGSSLROOTCERT", "/root/.postgresql/root.crt")
CRDB_CERT_URL = os.environ.get(
    "CRDB_CERT_URL",
    "https://cockroachlabs.cloud/clusters/feb4aca4-2e34-4c2f-8cba-6bcd643c3928/cert",
)
os.makedirs(os.path.dirname(CERT_PATH), exist_ok=True)

if not os.path.exists(CERT_PATH):
    logger.info("Downloading CockroachDB CA cert...")
    urllib.request.urlretrieve(CRDB_CERT_URL, CERT_PATH)
    logger.info(f"CA cert saved to {CERT_PATH}")

# Add flows to path
FLOWS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, FLOWS_DIR)

def test_db():
    """Verify CockroachDB connection before starting."""
    import psycopg2
    host = os.environ.get("TSHIRT_DB_HOST", "localhost")
    port = int(os.environ.get("TSHIRT_DB_PORT", "26257"))
    dbname = os.environ.get("TSHIRT_DB_NAME", "defaultdb")
    user = os.environ.get("TSHIRT_DB_USER", "prefect")
    password = os.environ.get("TSHIRT_DB_PASSWORD", "")
    
    conn = psycopg2.connect(
        host=host, port=port, dbname=dbname,
        user=user, password=password,
        sslmode=os.environ.get("PGSSLMODE", "verify-full"),
        sslrootcert=CERT_PATH,
    )
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM keyword_research_stats")
    count = cur.fetchone()[0]
    conn.close()
    return count

def main():
    _start_health_server()
    logger.info("=" * 60)
    logger.info("PREFECT CLOUD RUNNER (Docker) starting...")
    logger.info(f"  DB: {os.environ.get('TSHIRT_DB_HOST')}:{os.environ.get('TSHIRT_DB_PORT')}/{os.environ.get('TSHIRT_DB_NAME')}")
    logger.info(f"  Cloud API: {os.environ.get('PREFECT_API_URL', 'NOT SET')[:60]}...")
    logger.info(f"  SSL: {os.environ.get('PGSSLMODE')}")
    
    # Retry DB connection (CockroachDB serverless may cold-start)
    for attempt in range(5):
        try:
            count = test_db()
            logger.info(f"  DB OK: {count} rows in keyword_research_stats")
            break
        except Exception as e:
            logger.warning(f"  DB attempt {attempt+1}/5 failed: {e}")
            if attempt < 4:
                time.sleep(10)
            else:
                logger.error("  DB connection FAILED after 5 attempts — exiting")
                sys.exit(1)
    
    # Import flows
    from scrapers.md_enrichment_flow import md_enrichment_flow
    from scrapers.niche_search_flow import niche_search_flow
    from scrapers.niche_competition_flow import niche_competition_flow
    from bananaflow.executor import bananaflow_execute
    from prefect import serve
    
    logger.info("Registering deployments with Prefect Cloud...")
    
    # Memory-optimized: limit=1 ensures only 1 Prefect engine subprocess at a time
    # (~200 MB per subprocess). Crons staggered so they don't overlap.
    # Enrichment ~2h avg → every 2h; Niche-search ~45 min → every 1h; Competition ~15 min → every 30 min
    serve(
        md_enrichment_flow.to_deployment(
            name="cloud-enrichment",
            cron="0 */2 * * *",
            tags=["cloud", "enrichment", "docker"],
        ),
        niche_search_flow.to_deployment(
            name="cloud-niche-search",
            cron="15 * * * *",
            tags=["cloud", "niche-search", "docker"],
        ),
        niche_competition_flow.to_deployment(
            name="cloud-competition",
            cron="5,35 * * * *",
            tags=["cloud", "competition", "docker"],
        ),
        bananaflow_execute.to_deployment(
            name="cloud-bananaflow",
            tags=["cloud", "bananaflow", "gemini"],
        ),
        limit=1,  # sequential execution — saves ~400 MB RAM (1 subprocess vs 3)
    )

if __name__ == "__main__":
    main()
