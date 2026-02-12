#!/usr/bin/env python3
"""
PyInvoke API Server for AI Stack
Secure REST API for executing predefined invoke tasks
"""
import os
import time
import subprocess
from functools import wraps
from flask import Flask, request, jsonify
from werkzeug.exceptions import HTTPException

app = Flask(__name__)

# Helpers
def http_ping(url: str, timeout: int = 3):
    """
    Lightweight HTTP ping with timeout.
    Returns dict: { 'ok': bool, 'status': int or None, 'error': str or None }
    """
    try:
        import requests
        resp = requests.get(url, timeout=timeout)
        return {'ok': bool(resp.status_code and 200 <= resp.status_code < 400), 'status': resp.status_code, 'error': None}
    except Exception as e:
        return {'ok': False, 'status': None, 'error': str(e)}

# Configuration
MAX_TIMEOUT = 300
RATE_LIMIT_CALLS = 10
RATE_LIMIT_PERIOD = 60
API_TOKEN = os.environ.get('INVOKE_API_TOKEN')

# Allowed tasks whitelist
ALLOWED_TASKS = {
    'stack.start', 'stack.stop', 'stack.restart', 'stack.status', 
    'stack.logs', 'stack.test', 'stack.pull', 'stack.build',
    'stack.shell', 'stack.exec',
    'db.backup', 'db.restore', 'db.ensure-flowise',
    'cleanup.containers', 'cleanup.images', 'cleanup.volumes', 'cleanup.all'
}

# Rate limiting storage
rate_calls = {}

def require_auth(f):
    """Authentication decorator"""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not API_TOKEN:
            app.logger.warning("INVOKE_API_TOKEN not set - API is unauthenticated!")
            return f(*args, **kwargs)
        
        auth_header = request.headers.get('Authorization', '')
        if not auth_header.startswith('Bearer '):
            return jsonify({'error': 'Authentication required'}), 401
        
        token = auth_header.split(' ', 1)[1]
        if token != API_TOKEN:
            return jsonify({'error': 'Invalid token'}), 403
        
        return f(*args, **kwargs)
    return wrapper

def rate_limit(f):
    """Rate limiting decorator"""
    @wraps(f)
    def wrapper(*args, **kwargs):
        now = time.time()
        ip = request.remote_addr or 'unknown'
        
        # Clean old entries and check rate
        calls = [t for t in rate_calls.get(ip, []) if now - t < RATE_LIMIT_PERIOD]
        
        if len(calls) >= RATE_LIMIT_CALLS:
            return jsonify({
                'error': 'Rate limit exceeded',
                'retry_after': RATE_LIMIT_PERIOD
            }), 429
        
        calls.append(now)
        rate_calls[ip] = calls
        
        return f(*args, **kwargs)
    return wrapper

@app.errorhandler(Exception)
def handle_exception(e):
    """Global error handler"""
    if isinstance(e, HTTPException):
        return jsonify({'error': e.description}), e.code
    
    app.logger.error(f"Unhandled exception: {e}")
    return jsonify({'error': 'Internal server error'}), 500

@app.get('/health')
def health():
    """Health check endpoint with diagnostics"""
    diagnostics = {}

    # Try to detect docker and compose availability inside the container/image
    try:
        docker_path = subprocess.run(
            ["bash", "-lc", "which docker"],
            capture_output=True, text=True, timeout=3, check=False
        )
        diagnostics["docker"] = docker_path.stdout.strip() or docker_path.stderr.strip()
    except Exception as e:
        diagnostics["docker"] = f"error: {e}"

    try:
        compose_ver = subprocess.run(
            ["bash", "-lc", "docker compose version"],
            capture_output=True, text=True, timeout=5, check=False
        )
        diagnostics["compose"] = compose_ver.stdout.strip() or compose_ver.stderr.strip()
    except Exception as e:
        diagnostics["compose"] = f"error: {e}"

    # Prefect health pings (prod/test)
    # Host URLs
    prod_url = "http://localhost:4200/api/health"
    test_url = "http://localhost:4400/api/health"
    prod = http_ping(prod_url, timeout=3)
    test = http_ping(test_url, timeout=3)

    # If running in container, also try container alias derived from PREFECT_API_URL if present
    alias_check = None
    try:
        if in_container():
            api_env = os.getenv("PREFECT_API_URL", "").strip()
            if api_env:
                # normalize to health endpoint
                base = api_env.rstrip("/")
                if not base.endswith("/api"):
                    # assume full path already; fallback append /health
                    alias_url = f"{base}/health"
                else:
                    alias_url = f"{base}/health"
                alias_check = http_ping(alias_url, timeout=3)
                diagnostics["prefect_alias"] = {"url": alias_url, **alias_check}
    except Exception as e:
        diagnostics["prefect_alias"] = {"error": str(e)}

    return jsonify({
        'status': 'healthy',
        'service': 'PyInvoke API',
        'version': '1.3.1',
        'secure': bool(API_TOKEN),
        'diagnostics': diagnostics,
        'prefect': {
            'prod': {'url': prod_url, **prod},
            'test': {'url': test_url, **test},
        }
    })

@app.get('/tasks')
@require_auth
@rate_limit
def list_tasks():
    """List available tasks"""
    return jsonify({
        'available_tasks': sorted(ALLOWED_TASKS),
        'total_count': len(ALLOWED_TASKS)
    })

@app.post('/invoke/<task_name>')
@require_auth
@rate_limit
def invoke_task(task_name):
    """Execute an invoke task"""
    if task_name not in ALLOWED_TASKS:
        return jsonify({
            'error': f'Task not allowed: {task_name}',
            'allowed': sorted(ALLOWED_TASKS)
        }), 403
    
    # Parse request data
    data = request.get_json(silent=True) or {}
    args = data.get('args', [])
    timeout = min(int(data.get('timeout', 60)), MAX_TIMEOUT)
    
    if not isinstance(args, list):
        return jsonify({'error': 'args must be a list'}), 400
    
    # Build safe command
    safe_args = []
    for arg in args:
        if isinstance(arg, str) and (arg.startswith('--') or arg.startswith('-')):
            # Basic sanitization
            if any(char in arg for char in [';', '&', '|', '`', '$', '>', '<']):
                continue
            safe_args.append(arg)
    
    cmd = ['invoke', task_name] + safe_args
    
    try:
        result = subprocess.run(
            cmd,
            cwd='/app',
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False
        )
        
        return jsonify({
            'task': task_name,
            'success': result.returncode == 0,
            'return_code': result.returncode,
            'stdout': result.stdout[-10000:],  # Last 10KB
            'stderr': result.stderr[-10000:]
        })
        
    except subprocess.TimeoutExpired:
        return jsonify({
            'task': task_name,
            'success': False,
            'error': f'Task timed out after {timeout} seconds'
        }), 408

if __name__ == '__main__':
    port = int(os.environ.get('INVOKE_API_PORT', '5000'))
    
    if not API_TOKEN:
        print("⚠️  WARNING: INVOKE_API_TOKEN is not set - API is unauthenticated!")
        print("Set it in .env for production use.")
    
    app.run(host='0.0.0.0', port=port, debug=False)
