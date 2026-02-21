from prefect import flow, task
import subprocess
import sys

@task
def test_db_connection():
    """Test CockroachDB connectivity"""
    import psycopg2
    conn = psycopg2.connect(
        host="muted-owl-12761.jxf.cockroachlabs.cloud",
        port=26257,
        dbname="defaultdb",
        user="prefect",
        password="w_Pe0Bz_KHI7eF4GXasZ4g",
        sslmode="verify-full",
        sslrootcert="/tmp/root.crt"
    )
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM keyword_research_stats")
    count = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM keyword_products_enriched")
    enriched = cur.fetchone()[0]
    conn.close()
    return {"stats_keywords": count, "enriched_products": enriched}

@flow(name="cloud-db-test", log_prints=True)
def cloud_db_test():
    """Test flow to verify CockroachDB connection from Prefect Cloud"""
    # Install deps first
    subprocess.check_call([sys.executable, "-m", "pip", "install", "psycopg2-binary", "-q"])
    
    # Download CA cert
    import urllib.request
    import os
    os.makedirs("/tmp", exist_ok=True)
    urllib.request.urlretrieve(
        "https://cockroachlabs.cloud/clusters/feb4aca4-2e34-4c2f-8cba-6bcd643c3928/cert",
        "/tmp/root.crt"
    )
    
    result = test_db_connection()
    print(f"CockroachDB stats: {result}")
    return result

if __name__ == "__main__":
    cloud_db_test()
