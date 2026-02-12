"""
PyInvoke tasks for AI Stack v5.5
Professional task automation for AI Stack management
"""

import os
import json
import shutil
import gzip
import requests
from pathlib import Path
from datetime import datetime
from invoke import task, Collection

# Configuration
STACK_DIR = Path.cwd()
COMPOSE_CMD = "docker compose" if os.system("docker compose version >/dev/null 2>&1") == 0 else "docker-compose"
BACKUP_DIR = STACK_DIR / "backups"
ENV_FILE = STACK_DIR / ".env"
LOG_DIR = STACK_DIR / "logs"

# Ensure directories exist
BACKUP_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

def load_env():
    """Load environment variables from .env file"""
    if ENV_FILE.exists():
        try:
            from dotenv import load_dotenv
            load_dotenv(ENV_FILE)
        except ImportError:
            # Fallback if python-dotenv not available
            for line in ENV_FILE.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    os.environ[key] = value.strip().strip('"\'')

def in_container():
    """Check if running inside a container"""
    return Path('/.dockerenv').exists() or os.environ.get('DOCKER_CONTAINER')

def get_service_url(name):
    """Get service URL based on environment"""
    urls = {
        'prefect': ('http://prefect:4200/api/health', 'http://localhost:4200/api/health'),
        'hasura': ('http://hasura:8080/healthz', 'http://localhost:8080/healthz'),
        'flowise': ('http://flowise:3000', 'http://localhost:3000'),
        'pyinvoke-api': ('http://pyinvoke-api:5000/health', 'http://localhost:8081/health'),
        'prometheus': ('http://prometheus:9090/-/healthy', 'http://localhost:9090/-/healthy'),
        'grafana': ('http://grafana:3000/api/health', 'http://localhost:3001/api/health'),
    }
    internal, external = urls.get(name, ('', ''))
    return internal if in_container() else external
def resolve_hasura_graphql_endpoint():
    """
    Resolve Hasura GraphQL endpoint based on runtime environment.
    - If running inside Docker container, prefer internal service name.
    - If running on host, prefer localhost mapping.
    - Fallback: transform health URL from get_service_url('hasura') to /v1/graphql.
    """
    env_endpoint = os.getenv("HASURA_GRAPHQL_ENDPOINT", "").strip()
    if in_container():
        # Use internal service DNS or env if provided
        return env_endpoint or "http://hasura:8080/v1/graphql"

    # Host runtime: prefer localhost if env points to container DNS
    if env_endpoint:
        if "hasura:8080" in env_endpoint:
            return env_endpoint.replace("hasura:8080", "localhost:8080")
        return env_endpoint

    # No env set: derive from health URL mapping
    base = get_service_url("hasura")
    if base:
        return base.replace("/healthz", "/v1/graphql")

    # Final fallback
    return "http://localhost:8080/v1/graphql"

# Stack Management Tasks
@task
def start(c):
    """Start AI Stack"""
    print("🚀 Starting AI Stack...")
    c.run(f"{COMPOSE_CMD} up -d --remove-orphans")
    print("✅ AI Stack started")

@task
def stop(c):
    """Stop AI Stack"""
    print("🛑 Stopping AI Stack...")
    c.run(f"{COMPOSE_CMD} down")
    print("✅ AI Stack stopped")

@task
def restart(c):
    """Restart AI Stack"""
    stop(c)
    import time
    time.sleep(3)
    start(c)

@task
def status(c):
    """Show stack status"""
    c.run(f"{COMPOSE_CMD} ps")
    c.run("docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}'", warn=True)

@task
def logs(c, service="", follow=False, tail=100):
    """Show service logs"""
    follow_flag = "-f" if follow else ""
    service_name = service or ""
    c.run(f"{COMPOSE_CMD} logs {follow_flag} --tail={tail} {service_name}")

@task
def test(c, detailed=False, service=None):
    """Run health checks"""
    print("🔍 Running health checks...")
    load_env()
    # Diagnostic: show resolved URLs
    services_urls = {
        'prefect': get_service_url('prefect'),
        'hasura': get_service_url('hasura'),
        'flowise': get_service_url('flowise'),
        'pyinvoke-api': get_service_url('pyinvoke-api'),
        'prometheus': get_service_url('prometheus'),
        'grafana': get_service_url('grafana'),
    }
    print("🔗 Resolved service URLs:")
    for k, v in services_urls.items():
        print(f" - {k}: {v}")
    
    checks = {
        'postgres': lambda: c.run(
            f"{COMPOSE_CMD} exec -T postgres pg_isready -U {os.getenv('POSTGRES_USER', 'aistack')}",
            hide=True, warn=True
        ).ok,
        'prefect': lambda: requests.get(get_service_url('prefect'), timeout=5).status_code == 200,
        'hasura': lambda: requests.get(get_service_url('hasura'), timeout=5).status_code == 200,
        'flowise': lambda: requests.get(get_service_url('flowise'), timeout=5).status_code == 200,
        'pyinvoke-api': lambda: requests.get(get_service_url('pyinvoke-api'), timeout=5).status_code == 200,
        'prometheus': lambda: requests.get(get_service_url('prometheus'), timeout=5).status_code == 200,
        'grafana': lambda: requests.get(get_service_url('grafana'), timeout=5).status_code == 200,
    }
    
    if service:
        checks = {service: checks.get(service)}
    
    all_ok = True
    for name, check_fn in checks.items():
        if not check_fn:
            continue
        try:
            result = check_fn()
            status = '✅' if result else '❌'
            print(f"{name}: {status}")
            all_ok &= bool(result)
        except Exception as e:
            print(f"{name}: ❌ ({e})")
            all_ok = False
    
    if detailed:
        user = os.getenv('POSTGRES_USER', 'aistack')
        db = os.getenv('POSTGRES_DB', 'aistack_db')
        print("\n🔬 Detailed checks:")
        c.run(f"{COMPOSE_CMD} exec -T postgres psql -U {user} -d {db} -c 'SELECT version();'", warn=True)
        c.run(f"{COMPOSE_CMD} exec -T postgres psql -U {user} -l | grep flowise_db", warn=True)
    
    if not all_ok:
        raise Exception("Some health checks failed")

@task
def pull(c):
    """Pull latest images"""
    print("📦 Pulling latest images...")
    c.run(f"{COMPOSE_CMD} pull")
    print("✅ Images updated")

@task  
def build(c, service=""):
    """Build images"""
    print("🔨 Building images...")
    c.run(f"{COMPOSE_CMD} build {service}")
    print("✅ Build completed")

# Database Tasks
@task
def db_backup(c):
    """Backup all databases"""
    load_env()
    user = os.getenv('POSTGRES_USER', 'aistack')
    password = os.getenv('POSTGRES_PASSWORD', '')
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = BACKUP_DIR / timestamp
    backup_path.mkdir(parents=True, exist_ok=True)
    
    databases = [os.getenv('POSTGRES_DB', 'aistack_db'), 'flowise_db']
    
    for db in databases:
        output_file = backup_path / f"{db}.dump.gz"
        print(f"💾 Backing up {db} to {output_file}")
        c.run(
            f"{COMPOSE_CMD} exec -T postgres bash -lc "
            f"\"PGPASSWORD={password} pg_dump -U {user} -d {db} -Fc\" | gzip > {output_file}",
            warn=True
        )
    
    # Create manifest
    manifest = {
        'timestamp': timestamp,
        'version': '5.5-enhanced',
        'databases': databases,
        'files': [p.name for p in backup_path.glob('*')]
    }
    (backup_path / 'manifest.json').write_text(json.dumps(manifest, indent=2))
    
    print(f"✅ Backup completed: {backup_path}")

@task
def db_restore(c, backup_dir, database=None):
    """Restore databases from backup"""
    load_env()
    user = os.getenv('POSTGRES_USER', 'aistack')
    password = os.getenv('POSTGRES_PASSWORD', '')
    backup_path = Path(backup_dir)
    
    if not backup_path.exists():
        raise FileNotFoundError(f"Backup directory not found: {backup_path}")
    
    for dump_file in backup_path.glob("*.dump.gz"):
        db_name = 'flowise_db' if 'flowise' in dump_file.name else os.getenv('POSTGRES_DB', 'aistack_db')
        
        if database and database != db_name:
            continue
        
        print(f"♻️  Restoring {db_name} from {dump_file.name}")
        c.run(
            f"gunzip -c {dump_file} | {COMPOSE_CMD} exec -T postgres bash -lc "
            f"\"PGPASSWORD={password} pg_restore -U {user} -d {db_name} --clean --if-exists\"",
            warn=True
        )
    
    print("✅ Restore completed")

@task
def db_ensure_flowise(c):
    """Ensure flowise_db exists"""
    load_env()
    user = os.getenv('POSTGRES_USER', 'aistack')
    password = os.getenv('POSTGRES_PASSWORD', '')
    
    query = "SELECT 1 FROM pg_database WHERE datname='flowise_db'"
    result = c.run(
        f'{COMPOSE_CMD} exec -T postgres bash -lc '
        f'"PGPASSWORD={password} psql -U {user} -d postgres -tAc \\"{query}\\""',
        hide=True, warn=True
    )
    
    if result.stdout.strip() == "1":
        print("✅ flowise_db already exists")
    else:
        print("📦 Creating flowise_db...")
        c.run(
            f'{COMPOSE_CMD} exec -T postgres bash -lc '
            f'"PGPASSWORD={password} createdb -U {user} flowise_db"',
            warn=True
        )
        print("✅ flowise_db created")

# Cleanup Tasks
@task
def clean_containers(c):
    """Remove stopped containers"""
    c.run("docker container prune -f")

@task
def clean_images(c):
    """Remove unused images"""
    c.run("docker image prune -f")

@task
def clean_volumes(c):
    """Remove unused volumes"""
    c.run("docker volume prune -f")

@task
def clean_all(c):
    """Clean all Docker resources"""
    clean_containers(c)
    clean_images(c)
    c.run("docker network prune -f")

# Development Tasks
@task
def shell(c, service="prefect-worker"):
    """Open shell in service container"""
    c.run(f"{COMPOSE_CMD} exec {service} /bin/bash", pty=True)

@task
def exec(c, service, command):
    """Execute command in service container"""
    c.run(f"{COMPOSE_CMD} exec {service} {command}", pty=True)

# Hasura Tasks
@task
def hasura_check_marvin_table(c):
    """Check if 'marvin_results' table exists in Hasura"""
    load_env()
    endpoint = resolve_hasura_graphql_endpoint()
    admin_secret = os.getenv('HASURA_ADMIN_SECRET', '').strip()
    if not admin_secret:
        print("❌ Missing HASURA_ADMIN_SECRET in environment")
        return
    query = """
    query CheckMarvinResults {
      marvin_results(limit: 1) { id }
    }
    """
    headers = {
        "Content-Type": "application/json",
        "x-hasura-admin-secret": admin_secret,
    }
    try:
        resp = requests.post(endpoint, headers=headers, json={"query": query}, timeout=10)
        status = resp.status_code
        data = {}
        try:
            data = resp.json()
        except Exception:
            pass
        print(f"🔗 Hasura endpoint: {endpoint}, HTTP {status}")
        if status != 200:
            print(f"❌ HTTP error: {status}, body: {json.dumps(data)[:500]}")
            return
        if "errors" in data:
            print(f"❌ GraphQL errors: {data['errors']}")
            print("ℹ️ Likely missing table 'marvin_results' or permissions misconfigured.")
            return
        rows = data.get("data", {}).get("marvin_results", [])
        if isinstance(rows, list):
            print(f"✅ Table 'marvin_results' exists. Sample rows: {len(rows)}")
        else:
            print("✅ Table 'marvin_results' exists (response structure).")
    except Exception as e:
        print(f"❌ Exception while querying Hasura: {e}")

# Create task collections
stack = Collection("stack")
stack.add_task(start)
stack.add_task(stop)
stack.add_task(restart)
stack.add_task(status)
stack.add_task(logs)
stack.add_task(test)
stack.add_task(pull)
stack.add_task(build)
stack.add_task(shell)
stack.add_task(exec, name="exec")

db = Collection("db")
db.add_task(db_backup, "backup")
db.add_task(db_restore, "restore")
db.add_task(db_ensure_flowise, "ensure-flowise")

cleanup = Collection("cleanup")
cleanup.add_task(clean_containers, "containers")
cleanup.add_task(clean_images, "images")
cleanup.add_task(clean_volumes, "volumes")
cleanup.add_task(clean_all, "all")

hasura = Collection("hasura")
hasura.add_task(hasura_check_marvin_table, "check-marvin-table")

# Root namespace
ns = Collection()
ns.add_collection(stack)
ns.add_collection(db)
ns.add_collection(cleanup)
ns.add_collection(hasura)

# Add common tasks to root for convenience
ns.add_task(start)
ns.add_task(stop)
ns.add_task(status)
ns.add_task(test)

# Worker Tasks
@task
def worker_check_marvin(c, service="prefect-worker"):
    """Verify Marvin library availability in Prefect worker container"""
    load_env()
    print(f"🔍 Checking Marvin in service '{service}'...")
    res = c.run(
        f'{COMPOSE_CMD} exec -T {service} python -c "import marvin, sys; print(marvin.__version__)"',
        hide=True, warn=True
    )
    if res.ok and res.stdout.strip():
        print(f"✅ Marvin available: version {res.stdout.strip()}")
    else:
        print("❌ Marvin not available or import failed.")
        if res.stderr.strip():
            print(f"stderr: {res.stderr.strip()}")

@task
def worker_env_dump(c, service="prefect-worker"):
    """Dump environment variables related to OpenAI/OpenRouter/Marvin/Hasura in the worker container (values redacted)."""
    load_env()
    print(f"🔍 Dumping environment from service '{service}'...")
    cmd = (
        f"{COMPOSE_CMD} exec -T {service} bash -lc "
        "\"env | egrep -i '^(OPENAI|OPENROUTER|MARVIN_OPENAI|HASURA)_' | sed -E 's/=.*/=*** (redacted)/'\""
    )
    res = c.run(cmd, hide=False, warn=True)
    if not res.ok:
        print("❌ Failed to dump environment.")
        if res.stderr.strip():
            print(res.stderr.strip())

# Register worker collection and attach to root namespace
worker = Collection("worker")
worker.add_task(worker_check_marvin, "check-marvin")
worker.add_task(worker_env_dump, "env-dump")

# Attach to ns if available; fallback create minimal ns
try:
    ns.add_collection(worker)
except NameError:
    ns = Collection()
    ns.add_collection(worker)

# Flow Tasks - run Marvin Assist Flow with OpenRouter env
from invoke import task, Collection

@task
def flow_run_marvin_openrouter(c, prompt, context="", persist="true", service="prefect-worker"):
    """
    Run marvin_assist_flow inside Prefect worker with OpenRouter env configured via docker-compose.
    Arguments:
      - prompt: required analysis prompt
      - context: optional context string
      - persist: "true"/"false" to control Hasura persistence
      - service: docker service name (default: prefect-worker)
    """
    load_env()
    persist_flag = str(persist).lower() in {"true", "1", "yes", "y"}
    print("🚀 Running marvin_assist_flow with OpenRouter env present in worker...")
    cmd = (
        f"{COMPOSE_CMD} exec -T {service} python -m flows.marvin_assist_flow "
        f"--prompt \"{prompt}\" --context \"{context}\" --persist {'true' if persist_flag else 'false'}"
    )
    c.run(cmd, pty=False)

# Register flow collection and attach to root namespace
try:
    flow = Collection("flow")
    flow.add_task(flow_run_marvin_openrouter, "run-marvin-openrouter")
    ns.add_collection(flow)
except NameError:
    ns = Collection()
    flow = Collection("flow")
    flow.add_task(flow_run_marvin_openrouter, "run-marvin-openrouter")
    ns.add_collection(flow)
