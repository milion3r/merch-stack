from prefect import flow, task
from prefect.tasks import exponential_backoff
import requests

@task(retries=3, retry_delay_seconds=exponential_backoff(backoff_factor=2))
def fetch_data(url: str):
    """Fetch data from API with retry"""
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    return response.json()

@flow(log_prints=True)
def simple_fetch_workflow(api_url: str):
    """Simple API fetch workflow"""
    data = fetch_data(api_url)
    print(f"Fetched {len(data)} items")
    return data

if __name__ == "__main__":
    simple_fetch_workflow("https://api.example.com/data")