# API Reference - MerchDominator Parser

## Spis treści

- [Parser](#parser)
  - [parseMerchDominatorHtml](#parsemerchdominator-html)
  - [ProductData](#productdata)
  - [ParserOptions](#parseroptions)
- [Database](#database)
  - [saveProductsToDatabase](#saveproductstodatabase)
  - [SaveResult](#saveresult)
  - [SaveOptions](#saveoptions)
  - [analyzeResults](#analyzeresults)
- [Utils](#utils)
  - [parseAndSave](#parseandsave)
  - [version](#version)

## Parser

### parseMerchDominatorHtml

```typescript
function parseMerchDominatorHtml(
  html: string, 
  options: ParserOptions
): ProductData[]
```

Parsuje kod HTML z merchdominator.com i wyodrębnia z niego dane produktów.

#### Parametry

- `html` (string): Surowy kod HTML do sparsowania
- `options` ([ParserOptions](#parseroptions)): Opcje konfiguracyjne dla parsera

#### Zwraca

- Tablicę obiektów [ProductData](#productdata) zawierającą wyodrębnione informacje o produktach

#### Przykład użycia

```typescript
import { parseMerchDominatorHtml } from 'mdparser';

const html = '... kod HTML ...'; 
const products = parseMerchDominatorHtml(html, {
  marketplace_id: 1,
  max_products: 50,
  capture_html: true,
  strict_mode: false
});

console.log(`Sparsowano ${products.length} produktów`);
products.forEach(p => console.log(p.asin, p.title));
```

### ProductData

```typescript
interface ProductData {
  // Identyfikatory
  asin: string;
  marketplace_id: number;
  
  // Dane podstawowe
  title: string | null;
  price: number | null;
  currency_code: string | null;
  
  // Oceny i recenzje
  rating: number | null;
  reviews_count: number | null;
  
  // Rankingi
  bsr: number | null;
  bsr_30_days: number | null;
  
  // Linki i media
  product_url: string | null;
  image_urls: string[];
  
  // Szczegóły produktu
  bullet_points: string[];
  brand_name: string | null;
  product_type: string | null;
  publication_date: string | null;
  
  // Dodatkowe metadane
  scraped_at: string;
  data_product_id: string | null;
  
  // Surowe dane
  raw_data: {
    html_fragment: string;
    extracted_values: Record<string, unknown>;
    selectors_used: Record<string, string>;
    extraction_warnings: string[];
  }
}
```

Struktura danych dla sparsowanego produktu z merchdominator.com.

- `asin` - Unikalny identyfikator produktu Amazon (np. "B0FJ3XBCP5")
- `marketplace_id` - ID rynku (1=US, 2=UK, itd.)
- `title` - Pełny tytuł produktu
- `price` - Aktualna cena produktu jako liczba (np. 19.99)
- `currency_code` - Kod waluty (np. "USD", "EUR", "GBP")
- `rating` - Średnia ocena produktu (0-5)
- `reviews_count` - Liczba recenzji
- `bsr` - Best Sellers Rank (ranking sprzedaży)
- `bsr_30_days` - Średnie BSR z ostatnich 30 dni
- `product_url` - Link do strony produktu
- `image_urls` - Tablica linków do zdjęć produktu
- `bullet_points` - Tablica punktów opisu produktu
- `brand_name` - Nazwa marki
- `product_type` - Typ produktu (np. "T-Shirt", "Mug")
- `publication_date` - Data publikacji w formacie "YYYY-MM-DD"
- `scraped_at` - Data i czas parsowania (ISO format)
- `data_product_id` - ID wewnętrzne produktu z merchdominator
- `raw_data` - Surowe dane i metadane parsowania

### ParserOptions

```typescript
interface ParserOptions {
  marketplace_id: number;
  max_products?: number;
  strict_mode?: boolean;
  capture_html?: boolean;
}
```

Opcje konfiguracyjne dla parsera.

- `marketplace_id` - ID rynku (1=US, 2=UK, itd.) - **wymagane**
- `max_products` - Maksymalna liczba produktów do sparsowania (opcjonalnie)
- `strict_mode` - Czy odrzucać produkty z brakującymi polami (domyślnie: false)
- `capture_html` - Czy zapisywać surowy fragment HTML produktu (domyślnie: false)

## Database

### saveProductsToDatabase

```typescript
async function saveProductsToDatabase(
  products: ProductData[],
  supabase: SupabaseClient,
  options?: SaveOptions
): Promise<SaveResult>
```

Zapisuje sparsowane produkty do bazy danych Supabase.

#### Parametry

- `products` ([ProductData](#productdata)[]): Tablica produktów do zapisania
- `supabase` (SupabaseClient): Klient Supabase do komunikacji z bazą danych
- `options` ([SaveOptions](#saveoptions)): Opcje konfiguracyjne dla zapisu (opcjonalnie)

#### Zwraca

- Promise zwracający [SaveResult](#saveresult) z wynikami operacji zapisu

#### Przykład użycia

```typescript
import { createClient } from '@supabase/supabase-js';
import { saveProductsToDatabase } from 'mdparser';

const supabase = createClient(
  process.env.NEXT_PUBLIC_SUPABASE_URL!,
  process.env.SUPABASE_SERVICE_ROLE_KEY!
);

const result = await saveProductsToDatabase(products, supabase, {
  batchSize: 10,
  skipHistoryDuplicates: true,
  updateExisting: true,
  concurrencyLimit: 5,
  dryRun: false
});

console.log(`Zapisano: ${result.saved}, Zaktualizowano: ${result.updated}`);
```

### SaveResult

```typescript
interface SaveResult {
  saved: number;
  failed: number;
  updated: number;
  skipped: number;
  errors: Array<{
    asin: string;
    reason: string;
    error?: unknown;
  }>;
  performance: {
    totalTime: number;
    avgTimePerProduct: number;
    batchSize: number;
  };
}
```

Wynik operacji zapisu do bazy danych.

- `saved` - Liczba nowo zapisanych produktów
- `failed` - Liczba produktów z błędami
- `updated` - Liczba zaktualizowanych istniejących produktów
- `skipped` - Liczba pominiętych produktów
- `errors` - Tablica obiektów z informacjami o błędach
  - `asin` - ASIN produktu z błędem
  - `reason` - Powód błędu
  - `error` - Oryginalny obiekt błędu (opcjonalnie)
- `performance` - Metryki wydajności
  - `totalTime` - Całkowity czas operacji (ms)
  - `avgTimePerProduct` - Średni czas per produkt (ms)
  - `batchSize` - Rozmiar partii

### SaveOptions

```typescript
interface SaveOptions {
  batchSize?: number;
  skipHistoryDuplicates?: boolean;
  updateExisting?: boolean;
  concurrencyLimit?: number;
  dryRun?: boolean;
}
```

Opcje konfiguracyjne dla operacji zapisu.

- `batchSize` - Ile produktów przetwarzać w jednej partii (domyślnie: 10)
- `skipHistoryDuplicates` - Czy pomijać duplikaty w historii (domyślnie: true)
- `updateExisting` - Czy aktualizować istniejące produkty (domyślnie: true)
- `concurrencyLimit` - Limit równoległych operacji (domyślnie: 5)
- `dryRun` - Tryb testowy - bez faktycznego zapisu (domyślnie: false)

### analyzeResults

```typescript
function analyzeResults(results: SaveResult[]): void
```

Analizuje wyniki zapisu i wyświetla podsumowanie statystyk i błędów.

#### Parametry

- `results` ([SaveResult](#saveresult)[]): Tablica wyników zapisu do przeanalizowania

#### Zwraca

- Void (wyświetla podsumowanie w konsoli)

#### Przykład użycia

```typescript
import { analyzeResults } from 'mdparser';

// Po zapisaniu kilku partii
analyzeResults([result1, result2, result3]);
```

## Utils

### parseAndSave

```typescript
async function parseAndSave(
  html: string,
  options: {
    marketplace_id: number;
    max_products?: number;
    batchSize?: number;
    dryRun?: boolean;
    updateExisting?: boolean;
    capture_html?: boolean;
  },
  supabase?: SupabaseClient
): Promise<{
  parsed: number;
  products: ProductData[];
  saved?: number;
  updated?: number;
  skipped?: number;
  failed?: number;
  errors?: Array<{ asin: string; reason: string }>;
  performance?: {
    totalTime: number;
    avgTimePerProduct: number;
    batchSize: number;
  };
  dryRun?: boolean;
}>
```

Łączy operacje parsowania HTML i zapisu do bazy danych w jednej funkcji.

#### Parametry

- `html` (string): Surowy kod HTML do sparsowania
- `options` (object): Połączone opcje parsowania i zapisu
  - `marketplace_id` - ID rynku (1=US, 2=UK, itd.) - **wymagane**
  - `max_products` - Maksymalna liczba produktów do sparsowania (opcjonalnie)
  - `batchSize` - Rozmiar partii dla zapisu (domyślnie: 10)
  - `dryRun` - Tryb testowy (domyślnie: false)
  - `updateExisting` - Czy aktualizować istniejące (domyślnie: true)
  - `capture_html` - Czy zapisywać surowy HTML (domyślnie: false)
- `supabase` (SupabaseClient): Opcjonalny klient Supabase

#### Zwraca

- Promise z wynikami operacji parsowania i zapisu
  - `parsed` - Liczba sparsowanych produktów
  - `products` - Tablica sparsowanych produktów
  - `saved` - Liczba zapisanych produktów (tylko z Supabase)
  - `updated` - Liczba zaktualizowanych (tylko z Supabase)
  - `skipped` - Liczba pominiętych (tylko z Supabase)
  - `failed` - Liczba błędów (tylko z Supabase)
  - `errors` - Tablica błędów (tylko z Supabase)
  - `performance` - Metryki wydajności (tylko z Supabase)
  - `dryRun` - Czy był to tryb testowy

#### Przykład użycia

```typescript
import { createClient } from '@supabase/supabase-js';
import { parseAndSave } from 'mdparser';

const supabase = createClient(/* ... */);
const html = '... kod HTML ...';

// Parsuj i zapisz w jednym kroku
const result = await parseAndSave(
  html,
  { marketplace_id: 1, max_products: 50 },
  supabase
);

console.log(`Sparsowano: ${result.parsed}, Zapisano: ${result.saved}`);
```

### version

```typescript
const version: string
```

Bieżąca wersja biblioteki mdparser.

#### Przykład użycia

```typescript
import { version } from 'mdparser';

console.log(`Używana wersja mdparser: ${version}`);
``` 