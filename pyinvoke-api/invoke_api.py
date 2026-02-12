#!/usr/bin/env python3
"""
PyInvoke API Server for AI Stack
Secure REST API for executing predefined invoke tasks
"""
import os
import time
import json
import subprocess
from functools import wraps
from flask import Flask, request, jsonify
from werkzeug.exceptions import HTTPException

app = Flask(__name__)

# --- OpenClaw SSH via Paramiko ---
_openclaw_ssh = None

def _get_openclaw_ssh():
    """Lazy SSH connection to OpenClaw Pi (clawd)."""
    global _openclaw_ssh
    import paramiko
    if _openclaw_ssh and _openclaw_ssh.get_transport() and _openclaw_ssh.get_transport().is_active():
        return _openclaw_ssh
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    key_path = os.environ.get('OPENCLAW_SSH_KEY', os.path.expanduser('~/.ssh/id_ed25519'))
    host = os.environ.get('OPENCLAW_HOST', '192.168.1.45')
    user = os.environ.get('OPENCLAW_USER', 'pi')
    client.connect(host, username=user, key_filename=key_path, timeout=10)
    _openclaw_ssh = client
    return client

def _openclaw_exec(cmd: str, timeout: int = 60) -> dict:
    """Execute command on OpenClaw Pi via SSH."""
    ssh = _get_openclaw_ssh()
    _, stdout, stderr = ssh.exec_command(cmd, timeout=timeout)
    rc = stdout.channel.recv_exit_status()
    out = stdout.read().decode('utf-8', errors='replace').strip()
    err = stderr.read().decode('utf-8', errors='replace').strip()
    return {'stdout': out, 'stderr': err, 'return_code': rc}

# Helpers
def in_container():
    """Check if running inside a container"""
    return os.path.exists('/.dockerenv') or os.environ.get('DOCKER_CONTAINER')

def get_prefect_url(port=4200):
    """Get Prefect URL based on environment"""
    if in_container():
        return f"http://prefect:{port}/api/health"
    return f"http://localhost:{port}/api/health"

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
    'db.backup', 'db.restore',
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
    # Use dynamic URLs based on environment
    prod_url = get_prefect_url(4200)
    test_url = get_prefect_url(4400)
    prod = http_ping(prod_url, timeout=3)
    test = http_ping(test_url, timeout=3)

    # Additional alias check from environment variable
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
        'version': '1.4.0',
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

@app.post('/openclaw/<action>')
@require_auth
@rate_limit
def openclaw_action(action):
    """Execute OpenClaw browser commands on Pi.
    
    Actions: navigate, evaluate, snapshot, status, search, bsr
    """
    data = request.get_json(silent=True) or {}
    profile = data.get('profile', 'openclaw')
    timeout = min(int(data.get('timeout', 60)), MAX_TIMEOUT)

    try:
        if action == 'navigate':
            url = data.get('url', '')
            if not url:
                return jsonify({'error': 'url required'}), 400
            result = _openclaw_exec(
                f'openclaw browser navigate "{url}" --browser-profile {profile}',
                timeout=timeout
            )

        elif action == 'evaluate':
            fn = data.get('fn', '')
            if not fn:
                return jsonify({'error': 'fn (JavaScript) required'}), 400
            # Save JS to temp file and evaluate via cat
            import hashlib
            js_hash = hashlib.md5(fn.encode()).hexdigest()[:8]
            tmp_path = f'/tmp/eval_{js_hash}.js'
            ssh = _get_openclaw_ssh()
            sftp = ssh.open_sftp()
            with sftp.open(tmp_path, 'w') as f:
                f.write(fn)
            sftp.close()
            result = _openclaw_exec(
                f'openclaw browser evaluate --fn "$(cat {tmp_path})" --browser-profile {profile}',
                timeout=timeout
            )

        elif action == 'snapshot':
            efficient = data.get('efficient', True)
            flag = '--efficient' if efficient else ''
            result = _openclaw_exec(
                f'openclaw browser snapshot {flag} --browser-profile {profile}',
                timeout=timeout
            )

        elif action == 'status':
            result = _openclaw_exec(
                f'openclaw browser status --browser-profile {profile}',
                timeout=timeout
            )

        else:
            return jsonify({'error': f'Unknown action: {action}', 
                          'allowed': ['navigate', 'evaluate', 'snapshot', 'status']}), 400

        return jsonify({
            'action': action,
            'success': result['return_code'] == 0,
            **result
        })

    except Exception as e:
        return jsonify({'action': action, 'success': False, 'error': str(e)}), 500


# --- Raspberry Pi Monitoring ---

def _pi_parse_temp(raw: str) -> float:
    """Parse vcgencmd measure_temp output → float celsius."""
    import re
    m = re.search(r"temp=([\d.]+)", raw)
    return float(m.group(1)) if m else -1.0

@app.get('/pi/status')
@require_auth
def pi_status():
    """Get Raspberry Pi system health (CPU temp, load, memory, disk)."""
    try:
        cmds = {
            'temp': 'vcgencmd measure_temp',
            'uptime': 'cat /proc/uptime',
            'load': 'cat /proc/loadavg',
            'memory': 'free -b | grep Mem',
            'disk': "df -B1 / | tail -1",
            'cpu_count': 'nproc',
            'hostname': 'hostname',
            'cpu_freq': 'vcgencmd measure_clock arm',
            'throttled': 'vcgencmd get_throttled',
        }
        results = {}
        for key, cmd in cmds.items():
            try:
                r = _openclaw_exec(cmd, timeout=10)
                results[key] = r['stdout']
            except Exception:
                results[key] = None

        # Parse structured response
        temp_c = _pi_parse_temp(results.get('temp', '') or '')

        # Parse memory: "Mem: total used free shared buff/cache available"
        mem_parts = (results.get('memory') or '').split()
        mem_total = int(mem_parts[1]) if len(mem_parts) > 1 else 0
        mem_used = int(mem_parts[2]) if len(mem_parts) > 2 else 0
        mem_free = int(mem_parts[3]) if len(mem_parts) > 3 else 0
        mem_available = int(mem_parts[6]) if len(mem_parts) > 6 else 0

        # Parse disk: "dev blocks used avail use% mount"
        disk_parts = (results.get('disk') or '').split()
        disk_total = int(disk_parts[1]) if len(disk_parts) > 1 else 0
        disk_used = int(disk_parts[2]) if len(disk_parts) > 2 else 0
        disk_avail = int(disk_parts[3]) if len(disk_parts) > 3 else 0
        disk_pct = disk_parts[4] if len(disk_parts) > 4 else '0%'

        # Parse load
        load_parts = (results.get('load') or '').split()
        load_1m = float(load_parts[0]) if load_parts else 0.0
        load_5m = float(load_parts[1]) if len(load_parts) > 1 else 0.0
        load_15m = float(load_parts[2]) if len(load_parts) > 2 else 0.0

        # Parse uptime
        uptime_sec = float((results.get('uptime') or '0').split()[0])

        # Parse throttled
        throttled_raw = results.get('throttled') or ''
        is_throttled = '0x0' not in throttled_raw if throttled_raw else None

        # Alerts
        alerts = []
        if temp_c > 80:
            alerts.append(f"🔴 CRITICAL: CPU temp {temp_c}°C (>80°C)")
        elif temp_c > 70:
            alerts.append(f"🟡 WARNING: CPU temp {temp_c}°C (>70°C)")
        if mem_total and (mem_used / mem_total) > 0.9:
            alerts.append(f"🟡 WARNING: Memory {mem_used/mem_total*100:.0f}% used")
        if is_throttled:
            alerts.append("🔴 THROTTLING detected!")

        return jsonify({
            'hostname': results.get('hostname', 'unknown'),
            'cpu_temp_c': temp_c,
            'cpu_cores': int(results.get('cpu_count') or 0),
            'cpu_freq_raw': results.get('cpu_freq'),
            'load_1m': load_1m,
            'load_5m': load_5m,
            'load_15m': load_15m,
            'uptime_seconds': uptime_sec,
            'memory': {
                'total_bytes': mem_total,
                'used_bytes': mem_used,
                'free_bytes': mem_free,
                'available_bytes': mem_available,
                'used_pct': round(mem_used / mem_total * 100, 1) if mem_total else 0,
            },
            'disk': {
                'total_bytes': disk_total,
                'used_bytes': disk_used,
                'available_bytes': disk_avail,
                'used_pct': disk_pct,
            },
            'throttled': is_throttled,
            'alerts': alerts,
            'healthy': temp_c < 80 and not is_throttled,
        })
    except Exception as e:
        return jsonify({'error': str(e), 'healthy': False}), 500


@app.get('/pi/metrics')
def pi_metrics():
    """Prometheus-format metrics for Raspberry Pi hardware."""
    try:
        cmds = {
            'temp': 'vcgencmd measure_temp',
            'load': 'cat /proc/loadavg',
            'memory': 'free -b | grep Mem',
            'disk': "df -B1 / | tail -1",
            'throttled': 'vcgencmd get_throttled',
        }
        results = {}
        for key, cmd in cmds.items():
            try:
                r = _openclaw_exec(cmd, timeout=10)
                results[key] = r['stdout']
            except Exception:
                results[key] = ''

        temp_c = _pi_parse_temp(results.get('temp', ''))

        mem_parts = (results.get('memory') or '').split()
        mem_total = int(mem_parts[1]) if len(mem_parts) > 1 else 0
        mem_used = int(mem_parts[2]) if len(mem_parts) > 2 else 0
        mem_available = int(mem_parts[6]) if len(mem_parts) > 6 else 0

        disk_parts = (results.get('disk') or '').split()
        disk_total = int(disk_parts[1]) if len(disk_parts) > 1 else 0
        disk_used = int(disk_parts[2]) if len(disk_parts) > 2 else 0

        load_parts = (results.get('load') or '').split()
        load_1 = float(load_parts[0]) if load_parts else 0
        load_5 = float(load_parts[1]) if len(load_parts) > 1 else 0
        load_15 = float(load_parts[2]) if len(load_parts) > 2 else 0

        throttled_raw = results.get('throttled', '')
        throttled_val = 0 if '0x0' in throttled_raw else 1

        lines = [
            '# HELP pi_cpu_temperature_celsius Raspberry Pi CPU temperature',
            '# TYPE pi_cpu_temperature_celsius gauge',
            f'pi_cpu_temperature_celsius {temp_c}',
            '# HELP pi_load_1m 1-minute load average',
            '# TYPE pi_load_1m gauge',
            f'pi_load_1m {load_1}',
            '# HELP pi_load_5m 5-minute load average',
            '# TYPE pi_load_5m gauge',
            f'pi_load_5m {load_5}',
            '# HELP pi_load_15m 15-minute load average',
            '# TYPE pi_load_15m gauge',
            f'pi_load_15m {load_15}',
            '# HELP pi_memory_total_bytes Total memory in bytes',
            '# TYPE pi_memory_total_bytes gauge',
            f'pi_memory_total_bytes {mem_total}',
            '# HELP pi_memory_used_bytes Used memory in bytes',
            '# TYPE pi_memory_used_bytes gauge',
            f'pi_memory_used_bytes {mem_used}',
            '# HELP pi_memory_available_bytes Available memory in bytes',
            '# TYPE pi_memory_available_bytes gauge',
            f'pi_memory_available_bytes {mem_available}',
            '# HELP pi_disk_total_bytes Total disk in bytes',
            '# TYPE pi_disk_total_bytes gauge',
            f'pi_disk_total_bytes {disk_total}',
            '# HELP pi_disk_used_bytes Used disk in bytes',
            '# TYPE pi_disk_used_bytes gauge',
            f'pi_disk_used_bytes {disk_used}',
            '# HELP pi_throttled Whether Pi is throttled (1=throttled)',
            '# TYPE pi_throttled gauge',
            f'pi_throttled {throttled_val}',
        ]
        return '\n'.join(lines) + '\n', 200, {'Content-Type': 'text/plain; charset=utf-8'}
    except Exception as e:
        return f'# ERROR: {e}\n', 500, {'Content-Type': 'text/plain; charset=utf-8'}


if __name__ == '__main__':
    port = int(os.environ.get('INVOKE_API_PORT', '5000'))
    
    if not API_TOKEN:
        print("⚠️  WARNING: INVOKE_API_TOKEN is not set - API is unauthenticated!")
        print("Set it in .env for production use.")
    
    app.run(host='0.0.0.0', port=port, debug=False)
