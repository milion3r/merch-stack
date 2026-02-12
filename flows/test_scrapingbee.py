import requests

API_KEY = "88K90G0OKJ1F20NHYN13ZIH9Q67HOZG4RKLPTCMXETGU4BLJCZJSANTEN0NHG3C6BKC1PMAOZ5BZ310S"
TARGET_URL = "https://httpbin.org/ip"
SCRAPINGBEE_URL = "https://app.scrapingbee.com/api/v1/"

params = {
    'api_key': API_KEY,
    'url': TARGET_URL
}

print(f"Testing ScrapingBee API with key: {API_KEY[:5]}...{API_KEY[-5:]}")

try:
    response = requests.get(SCRAPINGBEE_URL, params=params, timeout=30)
    print(f"Status Code: {response.status_code}")
    if response.status_code == 200:
        print("Success! Response content:")
        print(response.text)
    else:
        print("Failed. Response content:")
        print(response.text)
except Exception as e:
    print(f"Request failed with exception: {e}")
