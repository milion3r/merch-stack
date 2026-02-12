# MerchDominator Parser v3.0

## Zmiana reguły kompletności
- Od teraz produkt musi mieć: `url`, `title`, `bsr`.
- `brand_name`, `publication_date`, `reviews_count` mogą być puste – parser je akceptuje.
- Rekordy bez `bsr` są odrzucane.

Prosty, wydajny parser HTML dla merchdominator.com z zapisem do Supabase.

## ✨ Cechy

- **Uproszczony kod** - ~350 linii zamiast 1000+
- **Niezawodny** - multiple fallbacki dla każdego pola
- **Szybki** - batch processing, prosty cache
- **Elastyczny** - tryb dry-run, łatwa konfiguracja
- **Kompletny** - parsowanie + zapis w jednej funkcji

## 📦 Instalacja

```bash
cd mdparser
npm install
```

## 🚀 Szybki start

### 1. Parsowanie HTML (dry run)

```typescript
import { parseAndSave } from 'mdparser';

const html = '<div data-asin="B0FJ3XBCP5">...</div>';
const result = await parseAndSave(html, null, { 
  marketplace_id: 1, 
  dry_run: true 
});

console.log(`Znaleziono ${result.products} produktów`);
```

### 2. Parsowanie i zapis do Supabase

```typescript
import { createClient } from '@supabase/supabase-js';
import { parseAndSave } from 'mdparser';

const supabase = createClient(SUPABASE_URL, SUPABASE_KEY);
const result = await parseAndSave(html, supabase, {
  marketplace_id: 1,
  dry_run: false
});

console.log(`Zapisano ${result.saved} z ${result.products} produktów`);
```

### 3. Użycie z API Next.js

```typescript
// app/api/parse/route.ts
import { parseAndSave } from 'mdparser';

export async function POST(req: Request) {
  const { html, marketplace_id } = await req.json();
  const result = await parseAndSave(html, supabase, { marketplace_id });
  return Response.json(result);
}
```

## 📊 Struktura danych

Parser ekstraktuje następujące pola:

```typescript
{
  asin: string                  // Unikalny identyfikator Amazon
  marketplace_id: number        // ID rynku (1=US)
  title: string | null          // Nazwa produktu
  price: number | null          // Cena
  currency_code: string | null  // Kod waluty (USD, GBP, EUR, etc.)
  rating: number | null         // Ocena (0-5)
  reviews_count: number | null  // Liczba recenzji
  bsr: number | null            // Best Sellers Rank
  bsr_30_days: number | null    // Średni BSR z 30 dni
  product_url: string | null    // Link do produktu
  image_urls: string[]          // Zdjęcia produktu
  bullet_points: string[]       // Punkty opisu
  brand_name: string | null     // Marka
  product_type: string | null   // Typ produktu
  publication_date: string | null // Data publikacji (ISO)
  raw_data: {                   // Surowe dane
    html: string                // Fragment HTML (max 1KB)
    scraped_at: string          // Timestamp parsowania
  }
}
```

## 🧪 Testowanie

### Lokalny test z pliku

```bash
# Dry run
npm run parse -- --html ../Best\ Sellers.html --dry-run

# Z zapisem do bazy
npm run parse -- --html ../Best\ Sellers.html --marketplace 1
```

### Testy jednostkowe

```bash
npm test
```

## 🔧 Konfiguracja

### Zmienne środowiskowe

```env
# Supabase
SUPABASE_URL=https://xxx.supabase.co
SUPABASE_SERVICE_KEY=eyJxxx
```

### Opcje parsowania

```typescript
{
  marketplace_id: number  // ID rynku (domyślnie: 1)
  dry_run: boolean       // Tylko parsuj, bez zapisu (domyślnie: false)
}
```

## 📁 Struktura projektu

```
mdparser/
├── src/
│   ├── mdparser.ts      # Główny parser + saver
│   ├── index.ts         # Eksport publiczny
│   └── api/
│       └── route.ts     # Endpoint Next.js
├── tests/
│   └── parser.test.ts   # Testy jednostkowe
├── examples/
│   └── test-local.ts    # CLI do testów
└── package.json
```

## 🎯 Przykłady selektorów

Parser używa wielu fallbacków dla niezawodności:

**ASIN:**
- `data-asin` (atrybut)
- `[data-asin]` (element z atrybutem)
- `.copy-product-asin` (klasa)
- `/dp/[ASIN]` w linkach
- Regex w HTML

**Cena:**
- `[title="Price"] span`
- `.price`
- `[data-price]`

**Obrazki:**
- `background-image` w stylach
- `[data-url]` atrybuty
- `img[src]` elementy

## 🚀 Wydajność

- Parsowanie: ~1000 produktów/sekundę
- Zapis: 50 produktów/batch
- Cache: minimalizuje zapytania do słowników

## 📈 Migracja z v2

Główne zmiany:
- Jeden plik zamiast modułów
- `parseAndSave()` zamiast osobnych funkcji
- Uproszczone opcje
- Mniej dependencies

```typescript
// Było (v2)
const products = parseMerchDominatorHtml(html, options);
const result = await saveProductsToDatabase(products, supabase, saveOptions);

// Jest (v3)
const result = await parseAndSave(html, supabase, { marketplace_id: 1 });
```

## 📝 Licencja

MIT

## 🤝 Wsparcie

W razie problemów:
1. Sprawdź logi konsoli
2. Użyj `--verbose` dla debugowania
3. Przejrzyj testy jednostkowe

---

Stworzony z ❤️ przez Merch Nexus AI Team 