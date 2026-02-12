# System Parsowania MerchDominator 2.0

## 📋 Przegląd

Zaawansowany system parsowania HTML z merchdominator.com, zaprojektowany do ekstrakcji danych produktów i zapisu do bazy danych Supabase. System został zoptymalizowany pod kątem niezawodności, wydajności i łatwości utrzymania.

## 🚀 Kluczowe funkcje

- **Inteligentne parsowanie HTML** z wieloma fallbackami dla selektorów
- **Batch processing** z kontrolą współbieżności
- **Walidacja danych** z użyciem Zod
- **Inteligentna deduplikacja** w tabelach historycznych
- **Obsługa błędów** z szczegółowym logowaniem
- **Cache słowników** dla brands i product_types
- **BSR 30-dniowe** - dodatkowa metryka średniego BSR
- **Raw data storage** - przechowywanie surowych danych dla przyszłych migracji

## 📦 Instalacja

```bash
npm install cheerio zod dayjs @supabase/supabase-js p-limit
```

## 🏗️ Architektura

### 1. Parser (`merchdominator-parser.ts`)
- Ekstraktuje dane z HTML używając cheerio
- Wielopoziomowe selektory z fallbackami
- Walidacja danych z Zod
- Zapisuje surowe dane i użyte selektory

### 2. Database Saver (`database-saver.ts`)
- Batch processing z kontrolą współbieżności
- Cache dla słowników (brands, product_types)
- Inteligentna deduplikacja w historii
- Transakcyjność i obsługa błędów

### 3. API Route (`app/api/scraper/parse/route.ts`)
- Endpoint POST do parsowania i zapisu
- Walidacja request body
- Health check endpoint
- Szczegółowe odpowiedzi z metrykami

## 📊 Struktura danych

### ProductData
```typescript
{
  // Identyfikatory
  asin: string;              // B0FJ3XBCP5
  marketplace_id: number;    // 1 = US, 2 = UK, itd.
  
  // Dane podstawowe
  title: string | null;
  price: number | null;
  currency_code: string | null;  // USD, EUR, GBP
  
  // Oceny i recenzje
  rating: number | null;         // 0-5
  reviews_count: number | null;
  
  // Rankingi
  bsr: number | null;            // Best Sellers Rank
  bsr_30_days: number | null;    // Średnie BSR z 30 dni
  
  // Media i szczegóły
  product_url: string | null;
  image_urls: string[];
  bullet_points: string[];
  
  // Metadane
  brand_name: string | null;
  product_type: string | null;   // t-shirt, mug, itd.
  publication_date: string | null;
  scraped_at: string;           // ISO timestamp
  
  // Surowe dane
  raw_data: {
    html_fragment: string;
    extracted_values: Record<string, unknown>;
    selectors_used: Record<string, string>;
    extraction_warnings: string[];
  }
}
```

## 🔧 Użycie

### Podstawowe użycie parsera
```typescript
import { parseMerchDominatorHtml } from './merchdominator-parser';

const products = parseMerchDominatorHtml(htmlString, {
  marketplace_id: 1,
  max_products: 100,
  capture_html: true,
  strict_mode: false
});
```

### Zapis do bazy danych
```typescript
import { saveProductsToDatabase } from './database-saver';

const result = await saveProductsToDatabase(products, supabase, {
  batchSize: 10,
  skipHistoryDuplicates: true,
  updateExisting: true,
  concurrencyLimit: 5,
  dryRun: false
});

console.log(`Zapisano: ${result.saved}, Zaktualizowano: ${result.updated}`);
```

### API Endpoint
```bash
# Parsuj i zapisz produkty
curl -X POST http://localhost:3000/api/scraper/parse \
  -H "Content-Type: application/json" \
  -d '{
    "html": "<div data-asin=\"B0TEST123\">...</div>",
    "marketplace_id": 1,
    "options": {
      "max_products": 50,
      "batch_size": 10,
      "dry_run": false
    }
  }'

# Health check
curl http://localhost:3000/api/scraper/parse?test=health
```

## 🎯 Strategia selektorów

System używa wielopoziomowej strategii selektorów dla każdego pola:

### ASIN
1. `data-asin` atrybut
2. Element z `[data-asin]`
3. Ekstrakcja z URL `/dp/[ASIN]/`

### Tytuł
1. `[data-title]`
2. `.item-name a`
3. `h6.item-name > a`
4. `h5 .title`

### Cena
1. `div[title="Price"] span`
2. `.price`
3. `[data-price]`

### BSR
1. `div[title="Current BSR"] span`
2. `.bsr span`
3. `[data-bsr]`

## 🛡️ Obsługa błędów

### Parser
- Pomija produkty bez ASIN
- Zwraca `null` dla brakujących pól
- Zapisuje ostrzeżenia w `raw_data.extraction_warnings`
- Tryb strict vs non-strict

### Database Saver
- Retry logic dla transient errors
- Batch isolation - błąd jednego produktu nie zatrzymuje całej partii
- Szczegółowe logowanie błędów z kontekstem
- Rollback dla krytycznych błędów

## 📈 Wydajność

### Optymalizacje
- **Batch processing**: Przetwarzanie w partiach (domyślnie 10)
- **Concurrency limit**: Ograniczenie równoległych operacji (domyślnie 5)
- **Dictionary cache**: Cache dla brands i product_types
- **Selective updates**: Aktualizacja tylko zmienionych rekordów
- **History deduplication**: Pomijanie duplikatów w tabelach historycznych

### Metryki
```javascript
{
  performance: {
    totalTime: 5234,        // ms
    avgTimePerProduct: 52,  // ms
    batchSize: 10
  }
}
```

## 🧪 Testowanie

### Uruchomienie testów
```bash
npm test merchdominator-parser.test.ts
```

### Przykładowe testy
- Parsowanie podstawowych pól
- Obsługa brakujących danych
- Różne formaty cen i BSR
- Walidacja ASIN
- Parsowanie wielu produktów
- Limity i opcje

## 🔍 Monitoring

### Logi
```
[Parser] Znaleziono 48 kart produktów
[Parser] Sparsowano 45 produktów
[Parser] Ostrzeżenia (3): ["Brak ASIN - pomijam produkt", ...]
[Saver] Rozpoczynam zapis 45 produktów (batch: 10, concurrent: 5)
[Saver] Przetwarzam partię 1/5
[Saver] Zakończono zapis:
  - Zapisano nowych: 12
  - Zaktualizowano: 30
  - Pominięto: 2
  - Błędy: 1
  - Czas: 5.23s (116ms/produkt)
```

### Analiza wyników
```typescript
import { analyzeResults } from './database-saver';

analyzeResults([result1, result2, result3]);
// Wyświetla podsumowanie, top błędy, metryki wydajności
```

## 🚨 Znane ograniczenia

1. **Bullet points** - obecnie nie są ekstraktowane (brak w przykładowym HTML)
2. **Publication date** - trudna do znalezienia, zwykle `null`
3. **Product URL** - może wymagać dodatkowego scrapowania
4. **Obrazki** - tylko główne URL, bez wariantów

## 🔮 Przyszłe ulepszenia

1. **Incremental parsing** - parsowanie tylko nowych/zmienionych produktów
2. **WebSocket updates** - real-time aktualizacje podczas parsowania
3. **ML-based selectors** - uczenie się nowych selektorów
4. **Distributed processing** - rozproszenie na wiele workerów
5. **Historical analytics** - API do analizy trendów

## 📝 Licencja

MIT 