"""
Example 6: API Health Monitoring & Alerting
Demonstrates: monitoring, health checks, conditional logic, alerting
"""

import requests
from datetime import datetime, timedelta
from prefect import flow, task
from prefect.tasks import exponential_backoff
from prefect.logging import get_run_logger
from prefect.schedules import Interval
from typing import List, Dict
import pandas as pd


@task(retries=3, retry_delay_seconds=exponential_backoff(2))
def check_endpoint_health(url: str, timeout: int = 10) -> Dict:
    """
    Check health of single endpoint.
    
    Args:
        url: Endpoint URL
        timeout: Request timeout
    
    Returns:
        Health check result
    """
    logger = get_run_logger()
    
    start_time = datetime.now()
    
    try:
        response = requests.get(url, timeout=timeout)
        elapsed_ms = (datetime.now() - start_time).total_seconds() * 1000
        
        result = {
            'url': url,
            'status_code': response.status_code,
            'response_time_ms': round(elapsed_ms, 2),
            'healthy': response.status_code == 200,
            'timestamp': datetime.now().isoformat(),
            'error': None
        }
        
        if result['healthy']:
            logger.info(f"✅ {url} - OK ({elapsed_ms:.0f}ms)")
        else:
            logger.warning(f"⚠️ {url} - Status {response.status_code}")
        
        return result
        
    except Exception as e:
        elapsed_ms = (datetime.now() - start_time).total_seconds() * 1000
        logger.error(f"❌ {url} - Failed: {e}")
        
        return {
            'url': url,
            'status_code': None,
            'response_time_ms': round(elapsed_ms, 2),
            'healthy': False,
            'timestamp': datetime.now().isoformat(),
            'error': str(e)
        }


@task
def analyze_health_results(results: List[Dict]) -> Dict:
    """
    Analyze health check results.
    
    Args:
        results: List of health check results
    
    Returns:
        Analysis summary
    """
    logger = get_run_logger()
    
    df = pd.DataFrame(results)
    
    healthy_count = df['healthy'].sum()
    total_count = len(df)
    avg_response_time = df[df['healthy']]['response_time_ms'].mean()
    
    analysis = {
        'total_endpoints': total_count,
        'healthy_endpoints': int(healthy_count),
        'unhealthy_endpoints': int(total_count - healthy_count),
        'health_percentage': round(healthy_count / total_count * 100, 2) if total_count > 0 else 0,
        'avg_response_time_ms': round(avg_response_time, 2) if not pd.isna(avg_response_time) else None,
        'timestamp': datetime.now().isoformat()
    }
    
    logger.info(f"Health: {analysis['health_percentage']}% ({healthy_count}/{total_count})")
    
    return analysis


@task
def save_health_metrics(results: List[Dict], metrics_file: str = "./data/health_metrics.csv"):
    """
    Append health metrics to history file.
    
    Args:
        results: Health check results
        metrics_file: Path to metrics CSV
    """
    import os
    
    logger = get_run_logger()
    
    df = pd.DataFrame(results)
    
    # Append to existing file or create new
    if os.path.exists(metrics_file):
        df.to_csv(metrics_file, mode='a', header=False, index=False)
    else:
        os.makedirs(os.path.dirname(metrics_file), exist_ok=True)
        df.to_csv(metrics_file, index=False)
    
    logger.info(f"Saved {len(results)} health metrics to {metrics_file}")


@task
def check_alert_conditions(analysis: Dict, threshold: float = 80.0) -> bool:
    """
    Check if alert should be triggered.
    
    Args:
        analysis: Health analysis
        threshold: Health percentage threshold
    
    Returns:
        True if alert needed
    """
    logger = get_run_logger()
    
    health_pct = analysis['health_percentage']
    
    if health_pct < threshold:
        logger.warning(f"🚨 ALERT: Health below threshold ({health_pct}% < {threshold}%)")
        return True
    else:
        logger.info(f"✅ Health OK ({health_pct}% >= {threshold}%)")
        return False


@task
def send_alert(analysis: Dict, unhealthy_endpoints: List[str]):
    """
    Send alert notification.
    
    Args:
        analysis: Health analysis
        unhealthy_endpoints: List of failed endpoints
    """
    logger = get_run_logger()
    
    # In production: send email, Slack, PagerDuty, etc.
    alert_message = f"""
    🚨 API HEALTH ALERT 🚨
    
    Health: {analysis['health_percentage']}%
    Unhealthy: {analysis['unhealthy_endpoints']}/{analysis['total_endpoints']} endpoints
    
    Failed endpoints:
    {chr(10).join(f"  - {url}" for url in unhealthy_endpoints)}
    
    Timestamp: {analysis['timestamp']}
    """
    
    logger.warning(alert_message)
    print(alert_message)
    
    # TODO: Implement actual alerting (email, Slack webhook, etc.)


@flow(name="api-monitoring-pipeline", log_prints=True)
def api_monitoring_pipeline(
    endpoints: List[str] = None,
    alert_threshold: float = 80.0
):
    """
    Monitor multiple API endpoints and alert on issues.
    
    Args:
        endpoints: List of URLs to monitor
        alert_threshold: Health percentage threshold for alerts
    """
    if endpoints is None:
        endpoints = [
            "https://api.example.com/health",
            "https://api.example.com/status",
            "https://api2.example.com/ping"
        ]
    
    print(f"Monitoring {len(endpoints)} endpoints")
    
    # Check all endpoints
    results = []
    for url in endpoints:
        result = check_endpoint_health(url)
        results.append(result)
    
    # Analyze results
    analysis = analyze_health_results(results)
    
    # Save metrics
    save_health_metrics(results)
    
    # Check alert conditions
    alert_needed = check_alert_conditions(analysis, alert_threshold)
    
    if alert_needed:
        unhealthy = [r['url'] for r in results if not r['healthy']]
        send_alert(analysis, unhealthy)
    
    print(f"Monitoring complete: {analysis['health_percentage']}% healthy")
    
    return analysis


if __name__ == "__main__":
    api_monitoring_pipeline.serve(
        name="5min-api-monitor",
        schedules=[
            Interval(timedelta(minutes=5))  # Every 5 minutes
        ]
    )
