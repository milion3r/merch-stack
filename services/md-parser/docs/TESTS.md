# Dokumentacja testowa: mdparser 3.0.0

## Zakres
- Weryfikacja kompilacji TypeScript (build)
- Uruchomienie testów jednostkowych (Jest + ts-jest)
- Walidacja zgodności API po uproszczeniu parsera (parseAndSave)

## Środowisko
- System: Windows (PowerShell)
- Node: >= 18 (zgodnie z package.json)
- Pakiety: cheerio, zod, jest, ts-jest, typescript

## Komendy
```bash
# Build
npm run build

# Testy
npm test
```

## Wynik kompilacji (build)
```text
> mdparser@3.0.0 build
> tsc
```
Brak błędów kompilacji.

## Wynik testów (Jest)
```text
PASS tests/parser.test.ts
  MerchDominator Parser
    Basic Parsing
      √ should parse products in dry run mode (22 ms)
      √ should extract ASIN correctly (3 ms)
      √ should parse multiple products (4 ms)
      √ should handle empty HTML (1 ms)
    Field Extraction
      √ should extract all basic fields (3 ms)
    Error Handling
      √ should handle products without ASIN (1 ms)
      √ should continue parsing after error (3 ms)
    Currency Detection
      √ should detect USD currency (1 ms)
      √ should detect GBP currency (1 ms)
    Date Parsing
      √ should parse ISO dates (2 ms)
      √ should parse formatted dates (2 ms)

Test Suites: 1 passed, 1 total
Tests:       11 passed, 11 total
Snapshots:   0 total
Time:        2.902 s, estimated 5 s
Ran all test suites.
```

## Wnioski
- Parser w wersji uproszczonej (mdparser/src/mdparser.ts) przechodzi wszystkie istniejące testy (11/11).
- API `parseAndSave` działa w trybie dry-run oraz z mockowanym zapisem.
- Kluczowe funkcje ekstrakcji (ASIN, cena, BSR, daty, waluta, bullet points, obrazy tła/data-url) działają zgodnie z założeniami testów.

## Uwagi
- W PowerShell nie ma potrzeby używania rurociągu z `cat` podczas uruchamiania testów.
- Eksport kompatybilności wstecznej `parseMerchDominatorHtml` jest dostępny i wskazuje na `parseAndSave`. 