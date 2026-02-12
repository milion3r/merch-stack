# Schema bazy danych dla MerchDominator Parser

Ten dokument opisuje strukturę bazy danych używanej przez MerchDominator Parser do przechowywania danych o produktach i ich historii.

## Tabela: products

Główna tabela przechowująca dane o produktach.

| Kolumna | Typ | Opis |
|---------|-----|------|
| id | bigint | Klucz główny (auto-increment) |
| asin | varchar(10) | Unikalny identyfikator produktu Amazon |
| marketplace_id | integer | ID rynku (1=US, 2=UK, etc.) |
| title | text | Tytuł produktu |
| price | decimal(10,2) | Aktualna cena produktu |
| currency_code | varchar(3) | Kod waluty (USD, EUR, GBP, etc.) |
| rating | decimal(3,2) | Średnia ocena produktu (0-5) |
| reviews_count | integer | Liczba recenzji |
| bsr | integer | Best Sellers Rank (ranking sprzedaży) |
| product_url | text | URL do strony produktu |
| images | text[] | Tablica adresów URL obrazków |
| bullet_points | text[] | Tablica punktów opisu produktu |
| brand_id | integer | Klucz obcy do tabeli brands |
| product_type_id | integer | Klucz obcy do tabeli product_types |
| published_at | date | Data publikacji produktu |
| created_at | timestamp | Data dodania rekordu |
| updated_at | timestamp | Data ostatniej aktualizacji |
| raw_data | jsonb | Surowe dane w formacie JSON |

### Indeksy

- `products_pkey` - Klucz główny na kolumnie `id`
- `products_asin_marketplace_idx` - Unikalny indeks na `asin` + `marketplace_id`
- `products_brand_id_idx` - Indeks na `brand_id`
- `products_product_type_id_idx` - Indeks na `product_type_id`
- `products_bsr_idx` - Indeks na `bsr` (dla szybkiego sortowania)

## Tabela: brands

Słownik marek produktów.

| Kolumna | Typ | Opis |
|---------|-----|------|
| id | bigint | Klucz główny (auto-increment) |
| name | varchar(255) | Nazwa marki |
| normalized_name | varchar(255) | Znormalizowana nazwa (lowercase) |
| created_at | timestamp | Data dodania |

### Indeksy

- `brands_pkey` - Klucz główny na kolumnie `id`
- `brands_normalized_name_key` - Unikalny indeks na `normalized_name`

## Tabela: product_types

Słownik typów produktów.

| Kolumna | Typ | Opis |
|---------|-----|------|
| id | bigint | Klucz główny (auto-increment) |
| name | varchar(255) | Nazwa typu produktu (np. "T-Shirt", "Mug") |
| created_at | timestamp | Data dodania |

### Indeksy

- `product_types_pkey` - Klucz główny na kolumnie `id`
- `product_types_name_key` - Unikalny indeks na `name`

## Tabela: bsr_history

Historia zmian rankingu bestsellera (BSR).

| Kolumna | Typ | Opis |
|---------|-----|------|
| id | bigint | Klucz główny (auto-increment) |
| asin | varchar(10) | ASIN produktu |
| date | date | Data pomiaru |
| bsr | integer | Wartość BSR |
| created_at | timestamp | Data zapisu |

### Indeksy

- `bsr_history_pkey` - Klucz główny na kolumnie `id`
- `bsr_history_asin_date_key` - Unikalny indeks na `asin` + `date`
- `bsr_history_date_idx` - Indeks na `date` (dla zapytań analitycznych)

## Tabela: price_history

Historia zmian cen.

| Kolumna | Typ | Opis |
|---------|-----|------|
| id | bigint | Klucz główny (auto-increment) |
| asin | varchar(10) | ASIN produktu |
| date | date | Data pomiaru |
| price | decimal(10,2) | Wartość ceny |
| created_at | timestamp | Data zapisu |

### Indeksy

- `price_history_pkey` - Klucz główny na kolumnie `id`
- `price_history_asin_date_key` - Unikalny indeks na `asin` + `date`
- `price_history_date_idx` - Indeks na `date` (dla zapytań analitycznych)

## Tabela: review_history

Historia zmian ocen i liczby recenzji.

| Kolumna | Typ | Opis |
|---------|-----|------|
| id | bigint | Klucz główny (auto-increment) |
| asin | varchar(10) | ASIN produktu |
| date | date | Data pomiaru |
| rating | decimal(3,2) | Średnia ocena |
| reviews_count | integer | Liczba recenzji |
| created_at | timestamp | Data zapisu |

### Indeksy

- `review_history_pkey` - Klucz główny na kolumnie `id`
- `review_history_asin_date_key` - Unikalny indeks na `asin` + `date`
- `review_history_date_idx` - Indeks na `date` (dla zapytań analitycznych)

## Relacje

- `products.brand_id` → `brands.id` (wiele do jednego)
- `products.product_type_id` → `product_types.id` (wiele do jednego)
- `bsr_history.asin` → `products.asin` (wiele do jednego)
- `price_history.asin` → `products.asin` (wiele do jednego)
- `review_history.asin` → `products.asin` (wiele do jednego)

## Migracje

Tabele można utworzyć za pomocą następujących skryptów SQL:

### Tworzenie podstawowych tabel

```sql
-- Słownik marek
CREATE TABLE brands (
  id BIGSERIAL PRIMARY KEY,
  name VARCHAR(255) NOT NULL,
  normalized_name VARCHAR(255) UNIQUE NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Słownik typów produktów
CREATE TABLE product_types (
  id BIGSERIAL PRIMARY KEY,
  name VARCHAR(255) UNIQUE NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Główna tabela produktów
CREATE TABLE products (
  id BIGSERIAL PRIMARY KEY,
  asin VARCHAR(10) NOT NULL,
  marketplace_id INTEGER NOT NULL,
  title TEXT,
  price DECIMAL(10,2),
  currency_code VARCHAR(3),
  rating DECIMAL(3,2),
  reviews_count INTEGER,
  bsr INTEGER,
  product_url TEXT,
  images TEXT[],
  bullet_points TEXT[],
  brand_id INTEGER REFERENCES brands(id),
  product_type_id INTEGER REFERENCES product_types(id),
  published_at DATE,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  raw_data JSONB,
  UNIQUE(asin, marketplace_id)
);

-- Historia BSR
CREATE TABLE bsr_history (
  id BIGSERIAL PRIMARY KEY,
  asin VARCHAR(10) NOT NULL,
  date DATE NOT NULL,
  bsr INTEGER NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  UNIQUE(asin, date)
);

-- Historia cen
CREATE TABLE price_history (
  id BIGSERIAL PRIMARY KEY,
  asin VARCHAR(10) NOT NULL,
  date DATE NOT NULL,
  price DECIMAL(10,2) NOT NULL,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  UNIQUE(asin, date)
);

-- Historia recenzji
CREATE TABLE review_history (
  id BIGSERIAL PRIMARY KEY,
  asin VARCHAR(10) NOT NULL,
  date DATE NOT NULL,
  rating DECIMAL(3,2),
  reviews_count INTEGER,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  UNIQUE(asin, date)
);
```

### Tworzenie indeksów

```sql
-- Indeksy dla tabeli products
CREATE INDEX products_brand_id_idx ON products(brand_id);
CREATE INDEX products_product_type_id_idx ON products(product_type_id);
CREATE INDEX products_bsr_idx ON products(bsr);

-- Indeksy dla tabel historycznych
CREATE INDEX bsr_history_date_idx ON bsr_history(date);
CREATE INDEX price_history_date_idx ON price_history(date);
CREATE INDEX review_history_date_idx ON review_history(date);
```

## Funkcjonalność RLS (Row Level Security)

Jeśli używasz Supabase, zalecamy włączenie RLS (Row Level Security) i skonfigurowanie polityk dla bezpiecznego dostępu do danych:

```sql
-- Włącz RLS dla wszystkich tabel
ALTER TABLE products ENABLE ROW LEVEL SECURITY;
ALTER TABLE brands ENABLE ROW LEVEL SECURITY;
ALTER TABLE product_types ENABLE ROW LEVEL SECURITY;
ALTER TABLE bsr_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE price_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE review_history ENABLE ROW LEVEL SECURITY;

-- Przykładowa polityka - tylko uwierzytelnieni użytkownicy mogą czytać produkty
CREATE POLICY "Enable read access for authenticated users" 
ON products FOR SELECT 
TO authenticated 
USING (true);

-- Przykładowa polityka - tylko service role może zapisywać dane
CREATE POLICY "Enable insert access for service role" 
ON products FOR INSERT 
TO service_role 
USING (true);
```

## Uwagi

1. Pamiętaj o zastosowaniu indeksów dla pól często używanych w zapytaniach.
2. W przypadku dużych zbiorów danych rozważ partycjonowanie tabel historycznych według daty.
3. Dla lepszej wydajności zapytań analitycznych, rozważ stworzenie zmaterializowanych widoków z popularnymi agregacjami.
4. Zadbaj o regularne aktualizacje statystyk (VACUUM ANALYZE) dla zapewnienia optymalnej wydajności zapytań. 