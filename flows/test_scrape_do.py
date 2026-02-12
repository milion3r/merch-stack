import requests
import os
from prefect.blocks.system import Secret

try:
    api_key = Secret.load("scrape-do-api-key").get()
    print(f"Loaded key: {api_key[:5]}...{api_key[-5:]}")
except Exception as e:
    print(f"Error loading secret: {e}")
    exit(1)

target_url = "https://httpbin.org/ip"
api_url_http = f"http://api.scrape.do/?token={api_key}&url={target_url}"
api_url_https = f"https://api.scrape.do/?token={api_key}&url={target_url}"

print("\nTesting HTTP endpoint...")
try:
    r = requests.get(api_url_http, timeout=30)
    print(f"Status: {r.status_code}")
    print(f"Response: {r.text}")
except Exception as e:
    print(f"HTTP Request failed: {e}")

print("\nTesting HTTPS endpoint...")
try:
    r = requests.get(api_url_https, timeout=30)
    print(f"Status: {r.status_code}")
    print(f"Response: {r.text}")
except Exception as e:
    print(f"HTTPS Request failed: {e}")
