# Przewodnik kontrybutora - MerchDominator Parser

Dziękujemy za zainteresowanie projektem MerchDominator Parser! Twój wkład jest mile widziany i ceniony. Ten dokument zawiera wskazówki, które pomogą Ci w efektywnym włączeniu się w rozwój projektu.

## Jak zacząć

1. **Sklonuj repozytorium**

```bash
git clone https://github.com/twoj-username/mdparser.git
cd mdparser
```

2. **Zainstaluj zależności**

```bash
npm install
```

3. **Skonfiguruj środowisko**

Utwórz plik `.env.local` w głównym katalogu projektu i skonfiguruj zmienne środowiskowe:

```
NEXT_PUBLIC_SUPABASE_URL=https://twoj-projekt.supabase.co
SUPABASE_SERVICE_ROLE_KEY=service_role_key
```

## Struktura projektu

```
mdparser/
  ├── src/                  # Kod źródłowy
  │   ├── parser.ts         # Parser HTML
  │   ├── database.ts       # Moduł zapisujący do bazy danych
  │   ├── index.ts          # Eksporty publicznego API
  │   └── api/              # Integracja Next.js API Route
  ├── tests/                # Testy jednostkowe
  ├── examples/             # Przykładowe skrypty
  ├── docs/                 # Dokumentacja
  ├── dist/                 # Skompilowane pliki (generowane)
  └── package.json          # Definicja paczki
```

## Workflow rozwoju

1. **Utwórz branch dla swojej funkcjonalności**

```bash
git checkout -b feature/nazwa-funkcjonalnosci
```

2. **Rozwijaj i testuj kod**

```bash
# Uruchomienie testów
npm test

# Uruchomienie konkretnego testu
npm test -- -t "nazwa testu"

# Uruchomienie linta
npm run lint

# Formatowanie kodu
npm run format
```

3. **Przetestuj działanie na przykładowych danych**

```bash
# Parsowanie lokalnego pliku HTML
npm run parse -- "sciezka/do/pliku.html" 1 --verbose
```

4. **Zbuduj lokalną wersję**

```bash
npm run build
```

5. **Utwórz Pull Request**

Po zakończeniu pracy, wypchnij branch i utwórz Pull Request na GitHubie:

```bash
git push origin feature/nazwa-funkcjonalnosci
```

## Styl kodu

Projekt używa TypeScript i przestrzega następujących zasad stylu:

1. **Typy:** Używaj typów dla wszystkich funkcji i interfejsów
2. **Komentarze:** Używaj komentarzy JSDoc dla funkcji eksportowanych
3. **Formatowanie:** Projekt używa Prettier - uruchom `npm run format` przed zacommitowaniem zmian
4. **Linter:** Przestrzegaj zasad ESLint - uruchom `npm run lint` przed zacommitowaniem zmian

## Testowanie

Każda nowa funkcjonalność powinna zawierać testy. Projekt używa Jest do testowania:

```typescript
import { describe, it, expect } from '@jest/globals';
import { yourFunction } from '../src/module';

describe('yourFunction', () => {
  it('should do something specific', () => {
    const result = yourFunction('input');
    expect(result).toBe('expected output');
  });
});
```

## Dokumentacja

Dokumentacja jest równie ważna jak kod. Prosimy o:

1. Aktualizację plików w katalogu `/docs` jeśli zmieniłeś/aś API
2. Dodanie komentarzy JSDoc do nowych funkcji
3. Aktualizację README.md jeśli dodałeś/aś istotne funkcje
4. Aktualizację przykładów w `/examples` jeśli zmieniłeś/aś API

## Selektory HTML

Jeśli dodajesz lub modyfikujesz selektory HTML w pliku `parser.ts`, upewnij się, że:

1. Nowe selektory są dodane z odpowiednim priorytetem (najpierw najbardziej specyficzne)
2. Istnieją fallbacki dla różnych formatów HTML
3. Dodałeś/aś testy sprawdzające nowe selektory
4. Dokumentacja jest zaktualizowana o nowe pola

## Zgłaszanie problemów

Jeśli znajdziesz błąd lub masz propozycję ulepszenia, zgłoś to przez GitHub Issues:

1. Użyj szablonu dla danego typu zgłoszenia
2. Podaj jak najwięcej szczegółów
3. Dołącz przykładowy HTML, jeśli zgłaszasz problem z parsowaniem

## Commit Message Format

Przestrzegaj standardu Conventional Commits:

```
type(scope): krótki opis

Dłuższy opis jeśli potrzebny

BREAKING CHANGE: jeśli są niekompatybilne zmiany
```

Typy:
- `feat`: Nowa funkcjonalność
- `fix`: Naprawa błędu
- `docs`: Zmiany w dokumentacji
- `style`: Formatowanie, brakujące średniki, itp. (bez zmian w kodzie)
- `refactor`: Refaktoryzacja kodu
- `test`: Dodawanie testów
- `chore`: Aktualizacja zadań buildu, zarządzanie paczkami, itp.

## Pull Requests

Aby zwiększyć szanse na akceptację PR:

1. Upewnij się, że wszystkie testy przechodzą
2. Aktualizuj dokumentację jeśli to konieczne
3. Dodaj lub aktualizuj testy dla nowej funkcjonalności
4. Przestrzegaj stylu kodu i konwencji commitów
5. Ogranicz zakres zmian do jednej konkretnej funkcjonalności

## Licencja

Wnosząc wkład do tego projektu, zgadzasz się, że twoja praca będzie dostępna na licencji MIT, tej samej co projekt.

---

Dziękujemy za pomoc w rozwijaniu MerchDominator Parser! 