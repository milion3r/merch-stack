import requests
import json

# RapidAPI Configuration
RAPIDAPI_KEY = "a89eeaf0camshf2dbbb9d7b18967p10f31bjsne60ec849aa6c"

def test_uspto_trademark_search():
    """Test USPTO Trademark Search API"""
    print("=" * 60)
    print("Testing: USPTO Trademark Search API")
    print("=" * 60)
    
    # Correct endpoint from RapidAPI documentation
    url = "https://uspto-trademark-search-api.p.rapidapi.com/api/v1/searchTrademark"
    
    headers = {
        "X-RapidAPI-Key": RAPIDAPI_KEY,
        "X-RapidAPI-Host": "uspto-trademark-search-api.p.rapidapi.com"
    }
    
    # Test with a known trademark
    querystring = {"keyword": "Nike"}
    
    try:
        response = requests.get(url, headers=headers, params=querystring, timeout=10)
        print(f"Status Code: {response.status_code}")
        print(f"Response Headers: {dict(response.headers)}")
        
        if response.status_code == 200:
            data = response.json()
            print(f"\nResponse Data (first 500 chars):")
            print(json.dumps(data, indent=2)[:500])
            return True, data
        else:
            print(f"Error Response: {response.text}")
            return False, None
            
    except Exception as e:
        print(f"Exception: {e}")
        return False, None

def test_trademark_lookup():
    """Test Trademark Lookup API"""
    print("\n" + "=" * 60)
    print("Testing: Trademark Lookup API")
    print("=" * 60)
    
    # Endpoint from RapidAPI - appears to use /google/namesearch/{page}/{limit}
    # Let's try with page=1, limit=10
    url = "https://trademark-lookup-api.p.rapidapi.com/google/namesearch/1/10"
    
    headers = {
        "X-RapidAPI-Key": RAPIDAPI_KEY,
        "X-RapidAPI-Host": "trademark-lookup-api.p.rapidapi.com"
    }
    
    # Test with a known trademark
    querystring = {"keyword": "Nike"}
    
    try:
        response = requests.get(url, headers=headers, params=querystring, timeout=10)
        print(f"Status Code: {response.status_code}")
        print(f"Response Headers: {dict(response.headers)}")
        
        if response.status_code == 200:
            data = response.json()
            print(f"\nResponse Data (first 500 chars):")
            print(json.dumps(data, indent=2)[:500])
            return True, data
        else:
            print(f"Error Response: {response.text}")
            return False, None
            
    except Exception as e:
        print(f"Exception: {e}")
        return False, None

if __name__ == "__main__":
    # Test both APIs
    success1, data1 = test_uspto_trademark_search()
    success2, data2 = test_trademark_lookup()
    
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"USPTO Trademark Search API: {'✓ WORKS' if success1 else '✗ FAILED'}")
    print(f"Trademark Lookup API: {'✓ WORKS' if success2 else '✗ FAILED'}")
