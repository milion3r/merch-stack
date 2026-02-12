import requests
from bs4 import BeautifulSoup
import urllib.parse
import re
import csv
import time
import random
import sys
import base64

# --- Konfiguracja ---
API_KEY = 'TWÓJ_KLUCZ_API_SCRAPE_DO'  # Wpisz swój klucz API
KEYWORD = 't-shirt for dad'  # Domyślne słowo kluczowe
OUTPUT_FILE = 'amazon_bsr_results.csv'  # Plik wyjściowy
BASE_URL = 'https://www.amazon.com'
PRODUCT_LIMIT = 20  # Limit produktów do pobrania
MAX_RETRIES = 3  # Maksymalna liczba ponownych prób

# --- Tryb dostępu do scrape.do ---
USE_API_MODE = True  # Używaj trybu API zamiast trybu proxy (domyślnie włączone)
USE_ALTERNATIVE_PROXY_METHOD = False  # Używane tylko gdy USE_API_MODE = False

# --- Konfiguracja Sticky Sessions ---
USE_STICKY_SESSION = True  # Użyj tej samej sesji/IP dla wszystkich żądań
SESSION_ID = 12345  # ID sesji (może być dowolna liczba między 0 a 1000000)

# Obsługa argumentów wiersza poleceń
if len(sys.argv) > 1:
    KEYWORD = sys.argv[1]

# --- Konfiguracja Proxy (ekonomiczna, 1 kredyt za żądanie) ---
# Zamiast używać formatu proxy w URL, używamy nagłówków uwierzytelniających
PROXY_HOST = 'proxy.scrape.do'
PROXY_PORT = '8080'

# Tworzymy bazowe nagłówki uwierzytelniające
if USE_STICKY_SESSION:
    # Z włączoną sticky session
    auth = f'{API_KEY}:sessionId={SESSION_ID}'
    print(f"Używam sticky session (ID: {SESSION_ID}) z metodą nagłówków")
else:
    # Bez sticky session
    auth = f'{API_KEY}:'

encoded_auth = base64.b64encode(auth.encode()).decode()

# Tworzymy nagłówki, które będą używane przy każdym żądaniu
base_headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml',
    'Accept-Language': 'en-US,en;q=0.9',
    'Proxy-Authorization': f'Basic {encoded_auth}'
}

# Adres proxy dla biblioteki requests - dwie możliwe metody
if USE_ALTERNATIVE_PROXY_METHOD:
    # Metoda alternatywna - używa autoryzacji w URL
    if USE_STICKY_SESSION:
        # Z włączoną sticky session
        proxies = {
            'http': f'http://{API_KEY}:sessionId={SESSION_ID}@{PROXY_HOST}:{PROXY_PORT}',
            'https': f'http://{API_KEY}:sessionId={SESSION_ID}@{PROXY_HOST}:{PROXY_PORT}',
        }
        print(f"Używam sticky session (ID: {SESSION_ID}) z autoryzacją w URL")
    else:
        # Bez sticky session
        proxies = {
            'http': f'http://{API_KEY}@{PROXY_HOST}:{PROXY_PORT}',
            'https': f'http://{API_KEY}@{PROXY_HOST}:{PROXY_PORT}',
        }
    # W tej metodzie nie używamy Proxy-Authorization
    del base_headers['Proxy-Authorization']
    print("Używam alternatywnej metody proxy z autoryzacją w URL")
else:
    # Metoda główna - używa nagłówka Proxy-Authorization
    proxies = {
        'http': f'http://{PROXY_HOST}:{PROXY_PORT}',
        'https': f'http://{PROXY_HOST}:{PROXY_PORT}',
    }

# --- Funkcje pomocnicze ---
# Śledzenie czasu ostatniego żądania dla sticky session
last_request_time = 0

def update_session_timer():
    """Aktualizuje czas ostatniego żądania dla sesji sticky."""
    global last_request_time
    last_request_time = time.time()

def is_session_active():
    """Sprawdza, czy sesja sticky jest nadal aktywna (mniej niż 5 minut od ostatniego żądania)."""
    if not USE_STICKY_SESSION:
        return True

    current_time = time.time()
    elapsed_time = current_time - last_request_time
    # Sesja wygasa po 5 minutach (300 sekund) bez aktywności
    return elapsed_time < 300

def debug_api_url(url):
    """Wyświetla szczegóły URL API bez ujawniania pełnego tokena."""
    # Ukrywamy faktyczny token API
    safe_url = re.sub(r'token=[^&]+', 'token=***API_KEY***', url)

    # Dzielimy URL na części dla łatwiejszego odczytu
    parts = safe_url.split('&')
    base = parts[0].split('?')

    print("\nAnaliza URL API:")
    print(f"Bazowy endpoint: {base[0]}?{base[1]}")
    print("Parametry:")
    for i, part in enumerate(parts[1:], 1):
        print(f"  {i}. {part}")
    print("")

def create_scrape_do_url(url, api_key, params=None):
    """Tworzy URL z wbudowanymi parametrami dla scrape.do w trybie API.
    Ta metoda może być użyta jako alternatywa do proxy, jeśli metody proxy nie działają."""
    base_url = f"http://api.scrape.do/?token={api_key}&url={urllib.parse.quote_plus(url)}"

    # Dodanie sessionId, jeśli używamy sticky sessions
    if USE_STICKY_SESSION and 'sessionId' not in (params or {}):
        base_url += f"&sessionId={SESSION_ID}"

    # Dodanie opcji premium, jeśli potrzebne
    # super=true dla residential proxy (10 kredytów/żądanie)
    # mobile=true dla mobile proxy (25 kredytów/żądanie)
    # Uwaga: Odkomentuj tylko jeśli potrzebujesz premium proxy i akceptujesz wyższe koszty
    # base_url += "&super=true"  # Residential proxy (10 kredytów)
    # base_url += "&mobile=true"  # Mobile proxy (25 kredytów)

    # Opcje obsługi captcha
    # Uwaga: Automatyczne rozwiązywanie captcha zwiększa koszt żądania
    # base_url += "&captcha=hcaptcha"  # Dla stron używających hCaptcha
    # base_url += "&captcha=recaptcha"  # Dla stron używających reCaptcha
    # base_url += "&captcha=imagetotext"  # Dla prostych captcha opartych na obrazach

    # Opcje renderowania JavaScript
    # Uwaga: Renderowanie JS zwiększa koszt o 3 kredyty za żądanie
    # base_url += "&render=true"  # Włącza renderowanie JavaScript

    # Dodaj opcjonalne parametry
    if params:
        for key, value in params.items():
            base_url += f"&{key}={value}"

    return base_url

def parse_search_page(html_content):
    """Ekstrahuje linki do produktów ze strony wyników wyszukiwania."""
    soup = BeautifulSoup(html_content, 'html.parser')
    product_links = []

    # Znajduje wszystkie organiczne wyniki (nie reklamy)
    results = soup.select('div[data-component-type="s-search-result"] a.a-link-normal.s-no-outline')
    for a in results:
        href = a.get('href')
        if href and '/dp/' in href:  # Upewniamy się, że to link do produktu
            if not href.startswith('http'):
                href = BASE_URL + href
            product_links.append(href)

    return product_links

def parse_product_page(html_content):
    """Parsuje stronę produktu w poszukiwaniu BSR i innych danych."""
    soup = BeautifulSoup(html_content, 'html.parser')
    bsr_cleaned = 'N/A'

    # --- TRZY METODY EKSTRAKCJI BSR ---

    # Metoda 1: Wyszukiwanie w bloku "detailBullets"
    detail_bullets = soup.select_one('#detailBullets_feature_div')
    if detail_bullets:
        bsr_item = detail_bullets.find('span', string=re.compile(r'Best Sellers Rank'))
        if bsr_item:
            bsr_text = bsr_item.find_next_sibling('span').get_text(strip=True)
            match = re.search(r'#([\d,]+)', bsr_text)
            if match:
                bsr_cleaned = f"#{match.group(1)}"

    # Metoda 2: Wyszukiwanie w tabeli z detalami produktu
    if bsr_cleaned == 'N/A':
        bsr_header = soup.find('th', string=re.compile(r'Best Sellers Rank'))
        if bsr_header:
            bsr_text = bsr_header.find_next_sibling('td').get_text(strip=True)
            match = re.search(r'#([\d,]+)', bsr_text)
            if match:
                bsr_cleaned = f"#{match.group(1)}"

    # Metoda 3: Wyszukiwanie w ogólnej liście (bardzo elastyczna)
    if bsr_cleaned == 'N/A':
        list_items = soup.find_all('li')
        for item in list_items:
            if 'Best Sellers Rank' in item.text:
                full_text = item.get_text(strip=True)
                match = re.search(r'#([\d,]+)', full_text)
                if match:
                    bsr_cleaned = f"#{match.group(1)}"
                    break

    # Metoda 4: Sprawdzanie sekcji produktowej
    if bsr_cleaned == 'N/A':
        product_details = soup.select('.a-section .a-row')
        for row in product_details:
            if 'Best Sellers Rank' in row.text:
                full_text = row.get_text(strip=True)
                match = re.search(r'#([\d,]+)', full_text)
                if match:
                    bsr_cleaned = f"#{match.group(1)}"
                    break

    return {
        'title': soup.select_one('span#productTitle').get_text(strip=True) if soup.select_one('span#productTitle') else 'N/A',
        'price': soup.select_one('.a-price .a-offscreen').get_text(strip=True) if soup.select_one('.a-price .a-offscreen') else 'N/A',
        'rating': soup.select_one('span.a-icon-alt').get_text(strip=True) if soup.select_one('span.a-icon-alt') else 'N/A',
        'reviews_count': soup.select_one('span#acrCustomerReviewText').get_text(strip=True) if soup.select_one('span#acrCustomerReviewText') else 'N/A',
        'bsr': bsr_cleaned,
    }

# --- Główna funkcja scrapera ---
def scrape_amazon():
    print(f"Rozpoczynam scrapowanie dla słowa kluczowego: '{KEYWORD}'")
    print("Używam ekonomicznego trybu proxy (1 kredyt za żądanie) z poprawnym uwierzytelnianiem")

    if USE_STICKY_SESSION:
        print(f"Włączona funkcja sticky session (ID: {SESSION_ID}) - ten sam adres IP dla całego procesu scrapowania")
        print("UWAGA: Sesja wygasa po 5 minutach braku aktywności")

    all_product_data = []
    try:
        # Kodowanie słowa kluczowego do URL
        encoded_keyword = urllib.parse.quote_plus(KEYWORD)
        search_url = f"{BASE_URL}/s?k={encoded_keyword}"

        # Aktualizujemy timer sesji sticky
        if USE_STICKY_SESSION:
            update_session_timer()

        print("Pobieram stronę wyników wyszukiwania...")
        search_response = requests.get(
            search_url, 
            proxies=proxies, 
            timeout=60,
            headers=base_headers
        )

        # Jeśli żądanie było udane, aktualizujemy timer sesji sticky
        if search_response.status_code == 200 and USE_STICKY_SESSION:
            update_session_timer()

        if search_response.status_code != 200:
            print(f"Błąd pobierania strony wyników: {search_response.status_code}")
            # Debugowanie odpowiedzi dla błędu proxy
            if search_response.status_code == 407:
                print("Wykryto błąd uwierzytelniania proxy (407).")
                print("Sprawdź poprawność klucza API i format nagłówków.")
                print("Nagłówki wysłane w żądaniu:")
                for name, value in search_response.request.headers.items():
                    if name != 'Proxy-Authorization':  # Nie pokazujemy pełnego tokena auth
                        print(f"  {name}: {value}")
                    else:
                        print(f"  {name}: [ZASZYFROWANY TOKEN]")
            return all_product_data

        product_links = parse_search_page(search_response.content)
        print(f"Znaleziono {len(product_links)} linków do produktów")

        # Ograniczamy liczbę produktów do limitu
        product_links = product_links[:PRODUCT_LIMIT]

        for i, link in enumerate(product_links):
            print(f"  - Przetwarzam produkt {i+1}/{len(product_links)}: {link.split('/dp/')[1].split('/')[0]}")

            # System ponownych prób
            for attempt in range(MAX_RETRIES):
                try:
                    # Opóźnienie między żądaniami (symulacja zachowania człowieka)
                    if i > 0:  # Pomijamy opóźnienie dla pierwszego produktu
                        sleep_time = random.uniform(2, 5)
                        print(f"    Czekam {sleep_time:.2f}s...")
                        time.sleep(sleep_time)

                    # Sprawdzamy, czy sesja sticky jest nadal aktywna
                    if USE_STICKY_SESSION and not is_session_active():
                        print("    Uwaga: Sesja sticky wygasła (brak aktywności przez 5+ minut). Odświeżam sesję...")
                        # Sesja zostanie automatycznie odnowiona przy kolejnym żądaniu

                    # Aktualizacja timera sesji przed żądaniem
                    if USE_STICKY_SESSION:
                        update_session_timer()

                    # Pobieranie strony produktu z poprawnymi nagłówkami uwierzytelniającymi
                    product_response = requests.get(
                        link, 
                        proxies=proxies, 
                        timeout=60,
                        headers=base_headers
                    )

                    # Aktualizacja timera sesji po udanym żądaniu
                    if product_response.status_code == 200 and USE_STICKY_SESSION:
                        update_session_timer()

                    if product_response.status_code == 200:
                        # Parsowanie danych produktu
                        product_data = parse_product_page(product_response.content)
                        product_data['url'] = link
                        all_product_data.append(product_data)
                        print(f"    Sukces! BSR: {product_data['bsr']}")
                        break  # Wyjście z pętli ponownych prób
                    else:
                        print(f"    Błąd ({product_response.status_code}). Próba {attempt + 1}/{MAX_RETRIES}...")
                        if attempt < MAX_RETRIES - 1:
                            wait_time = 5 * (attempt + 1)
                            print(f"    Czekam {wait_time}s przed ponowną próbą...")
                            time.sleep(wait_time)

                except requests.exceptions.RequestException as e:
                    print(f"    Błąd sieciowy: {e}. Próba {attempt + 1}/{MAX_RETRIES}...")
                    if attempt < MAX_RETRIES - 1:
                        wait_time = 5 * (attempt + 1)
                        print(f"    Czekam {wait_time}s przed ponowną próbą...")
                        time.sleep(wait_time)
            else:
                print(f"    Nie udało się pobrać produktu po {MAX_RETRIES} próbach.")

    except Exception as e:
        print(f"Wystąpił krytyczny błąd: {e}")

    finally:
        # Zapisywanie wyników
        if all_product_data:
            print(f"\nZakończono pobieranie. Zapisuję {len(all_product_data)} produktów do pliku {OUTPUT_FILE}...")

            # Zapisywanie do CSV
            fieldnames = all_product_data[0].keys()
            with open(OUTPUT_FILE, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(all_product_data)

            print(f"Zapisano pomyślnie do {OUTPUT_FILE}")

            # Podsumowanie
            bsr_count = sum(1 for product in all_product_data if product['bsr'] != 'N/A')
            print(f"Statystyki:\n - Produkty z BSR: {bsr_count}/{len(all_product_data)} ({bsr_count/len(all_product_data)*100:.1f}%)")

            # Informacje o sesji sticky
            if USE_STICKY_SESSION:
                if is_session_active():
                    session_status = "Aktywna"
                else:
                    session_status = "Wygasła (nieaktywna przez 5+ minut)"
                print(f" - Status sesji sticky (ID: {SESSION_ID}): {session_status}")
        else:
            print("Nie znaleziono żadnych danych do zapisania.")

    return all_product_data

# --- Implementacja trybu API ---
def scrape_amazon_api_mode():
    """Pełna implementacja scrapera używająca trybu API zamiast trybu proxy.
    Tryb API używa bezpośrednich żądań HTTP zamiast proxy, co rozwiązuje problemy z autoryzacją."""
    print(f"Rozpoczynam scrapowanie w trybie API dla słowa kluczowego: '{KEYWORD}'")
    print("Używam trybu API (1 kredyt za żądanie)")

    if USE_STICKY_SESSION:
        print(f"Używam sticky session (ID: {SESSION_ID}) w trybie API")

    all_product_data = []
    try:
        # Kodowanie słowa kluczowego do URL
        encoded_keyword = urllib.parse.quote_plus(KEYWORD)
        amazon_url = f"{BASE_URL}/s?k={encoded_keyword}"

        # Tworzenie URL w trybie API z ewentualną sesją sticky
        params = {}
        if USE_STICKY_SESSION:
            params['sessionId'] = SESSION_ID
            # Aktualizacja timera sesji
            update_session_timer()

        search_url = create_scrape_do_url(amazon_url, API_KEY, params)

        # Debugowanie URL API (wyświetla szczegóły żądania)
        debug_api_url(search_url)

        print("Pobieram stronę wyników wyszukiwania używając trybu API...")
        search_response = requests.get(
            search_url, 
            timeout=60,
            headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml',
                'Accept-Language': 'en-US,en;q=0.9'
            }
        )

        # Aktualizacja timera sesji po udanym żądaniu
        if search_response.status_code == 200 and USE_STICKY_SESSION:
            update_session_timer()

        if search_response.status_code != 200:
            print(f"Błąd pobierania strony wyników: {search_response.status_code}")
            return all_product_data

        product_links = parse_search_page(search_response.content)
        print(f"Znaleziono {len(product_links)} linków do produktów")

        # Ograniczamy liczbę produktów do limitu
        product_links = product_links[:PRODUCT_LIMIT]

        for i, link in enumerate(product_links):
            print(f"  - Przetwarzam produkt {i+1}/{len(product_links)}: {link.split('/dp/')[1].split('/')[0]}")

            # System ponownych prób
            for attempt in range(MAX_RETRIES):
                try:
                    # Opóźnienie między żądaniami (symulacja zachowania człowieka)
                    if i > 0:  # Pomijamy opóźnienie dla pierwszego produktu
                        sleep_time = random.uniform(2, 5)
                        print(f"    Czekam {sleep_time:.2f}s...")
                        time.sleep(sleep_time)

                    # Sprawdzamy, czy sesja sticky jest nadal aktywna
                    if USE_STICKY_SESSION and not is_session_active():
                        print("    Uwaga: Sesja sticky wygasła (brak aktywności przez 5+ minut). Odświeżam sesję...")

                    # Tworzenie URL produktu w trybie API
                    api_params = {}
                    if USE_STICKY_SESSION:
                        api_params['sessionId'] = SESSION_ID
                        # Aktualizacja timera sesji
                        update_session_timer()

                    product_api_url = create_scrape_do_url(link, API_KEY, api_params)

                    # Pobieranie strony produktu
                    product_response = requests.get(
                        product_api_url, 
                        timeout=60,
                        headers={
                            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                            'Accept': 'text/html,application/xhtml+xml,application/xml',
                            'Accept-Language': 'en-US,en;q=0.9'
                        }
                    )

                    # Aktualizacja timera sesji po udanym żądaniu
                    if product_response.status_code == 200 and USE_STICKY_SESSION:
                        update_session_timer()

                    if product_response.status_code == 200:
                        # Parsowanie danych produktu
                        product_data = parse_product_page(product_response.content)
                        product_data['url'] = link
                        all_product_data.append(product_data)
                        print(f"    Sukces! BSR: {product_data['bsr']}")
                        break  # Wyjście z pętli ponownych prób
                    else:
                        print(f"    Błąd ({product_response.status_code}). Próba {attempt + 1}/{MAX_RETRIES}...")
                        if attempt < MAX_RETRIES - 1:
                            wait_time = 5 * (attempt + 1)
                            print(f"    Czekam {wait_time}s przed ponowną próbą...")
                            time.sleep(wait_time)

                except requests.exceptions.RequestException as e:
                    print(f"    Błąd sieciowy: {e}. Próba {attempt + 1}/{MAX_RETRIES}...")
                    if attempt < MAX_RETRIES - 1:
                        wait_time = 5 * (attempt + 1)
                        print(f"    Czekam {wait_time}s przed ponowną próbą...")
                        time.sleep(wait_time)
            else:
                print(f"    Nie udało się pobrać produktu po {MAX_RETRIES} próbach.")

    except Exception as e:
        print(f"Wystąpił krytyczny błąd w trybie API: {e}")

    finally:
        # Zapisywanie wyników
        if all_product_data:
            print(f"\nZakończono pobieranie. Zapisuję {len(all_product_data)} produktów do pliku {OUTPUT_FILE}...")

            # Zapisywanie do CSV
            fieldnames = all_product_data[0].keys()
            with open(OUTPUT_FILE, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(all_product_data)

            print(f"Zapisano pomyślnie do {OUTPUT_FILE}")

            # Podsumowanie
            bsr_count = sum(1 for product in all_product_data if product['bsr'] != 'N/A')
            print(f"Statystyki:\n - Produkty z BSR: {bsr_count}/{len(all_product_data)} ({bsr_count/len(all_product_data)*100:.1f}%)")

            # Informacje o sesji sticky
            if USE_STICKY_SESSION:
                if is_session_active():
                    session_status = "Aktywna"
                else:
                    session_status = "Wygasła (nieaktywna przez 5+ minut)"
                print(f" - Status sesji sticky (ID: {SESSION_ID}): {session_status}")
        else:
            print("Nie znaleziono żadnych danych do zapisania.")

    return all_product_data

# --- Uruchomienie scrapera ---
if __name__ == "__main__":
    # Komunikat o kosztach
    print("\nAMAZON BSR SCRAPER - Tryb ekonomiczny (1 kredyt za żądanie)")
    print("=====================================================\n")

    # Wybór trybu na podstawie konfiguracji
    if USE_API_MODE:
        print("Używam trybu API (bezpośrednie URL) zamiast proxy - omija problemy z autoryzacją")
        print("To najbardziej niezawodny sposób używania scrape.do za 1 kredyt za żądanie")
        scrape_amazon_api_mode()
    else:
        print("Używam trybu proxy (może powodować błędy autoryzacji 407)")
        print("Rozważ zmianę USE_API_MODE=True jeśli wystąpią problemy z autoryzacją proxy")
        scrape_amazon()
