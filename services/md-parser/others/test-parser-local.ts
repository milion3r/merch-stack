// test-parser-local.ts
import { readFileSync } from 'fs';
import { createClient } from '@supabase/supabase-js';
import { parseMerchDominatorHtml } from './merchdominator-parser';
import { saveProductsToDatabase, analyzeResults } from './database-saver';

// Konfiguracja
const CONFIG = {
  htmlFile: process.argv[2] || 'Best Sellers.html',
  marketplaceId: parseInt(process.argv[3] || '1'),
  dryRun: process.argv.includes('--dry-run'),
  maxProducts: parseInt(process.argv[4] || '0') || undefined,
  verbose: process.argv.includes('--verbose')
};

// Inicjalizacja Supabase (opcjonalna dla dry-run)
function initSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY;
  
  if (!url || !key) {
    if (!CONFIG.dryRun) {
      throw new Error('Brak zmiennych środowiskowych SUPABASE_URL i SUPABASE_SERVICE_ROLE_KEY');
    }
    return null;
  }
  
  return createClient(url, key);
}

async function main() {
  console.log('=== MerchDominator Parser - Test Lokalny ===\n');
  console.log('Konfiguracja:');
  console.log(`  - Plik HTML: ${CONFIG.htmlFile}`);
  console.log(`  - Marketplace ID: ${CONFIG.marketplaceId}`);
  console.log(`  - Dry Run: ${CONFIG.dryRun}`);
  console.log(`  - Max produktów: ${CONFIG.maxProducts || 'wszystkie'}`);
  console.log(`  - Verbose: ${CONFIG.verbose}\n`);
  
  try {
    // 1. Wczytaj HTML
    console.log('[1/3] Wczytuję plik HTML...');
    const html = readFileSync(CONFIG.htmlFile, 'utf-8');
    console.log(`  ✓ Wczytano ${(html.length / 1024).toFixed(1)} KB\n`);
    
    // 2. Parsuj produkty
    console.log('[2/3] Parsuję produkty...');
    const startParse = Date.now();
    
    const products = parseMerchDominatorHtml(html, {
      marketplace_id: CONFIG.marketplaceId,
      max_products: CONFIG.maxProducts,
      capture_html: false, // Dla wydajności w testach
      strict_mode: false
    });
    
    const parseTime = Date.now() - startParse;
    console.log(`  ✓ Sparsowano ${products.length} produktów w ${parseTime}ms\n`);
    
    // Pokaż przykładowe produkty
    if (CONFIG.verbose && products.length > 0) {
      console.log('Przykładowe produkty:');
      products.slice(0, 3).forEach((p, i) => {
        console.log(`\n  ${i + 1}. ${p.asin} - ${p.title || 'Brak tytułu'}`);
        console.log(`     Cena: ${p.currency_code || '$'}${p.price || 'N/A'}`);
        console.log(`     BSR: ${p.bsr || 'N/A'} (30d: ${p.bsr_30_days || 'N/A'})`);
        console.log(`     Ocena: ${p.rating || 'N/A'} ⭐ (${p.reviews_count || 0} opinii)`);
        console.log(`     Marka: ${p.brand_name || 'N/A'}`);
        console.log(`     Typ: ${p.product_type || 'N/A'}`);
      });
      console.log('');
    }
    
    // Statystyki parsowania
    const stats = {
      total: products.length,
      withPrice: products.filter(p => p.price !== null).length,
      withBSR: products.filter(p => p.bsr !== null).length,
      withBSR30: products.filter(p => p.bsr_30_days !== null).length,
      withRating: products.filter(p => p.rating !== null).length,
      withBrand: products.filter(p => p.brand_name !== null).length,
      avgPrice: products
        .filter(p => p.price !== null)
        .reduce((sum, p) => sum + (p.price || 0), 0) / products.filter(p => p.price !== null).length || 0,
      avgBSR: products
        .filter(p => p.bsr !== null)
        .reduce((sum, p) => sum + (p.bsr || 0), 0) / products.filter(p => p.bsr !== null).length || 0
    };
    
    console.log('Statystyki parsowania:');
    console.log(`  - Z ceną: ${stats.withPrice}/${stats.total} (${(stats.withPrice/stats.total*100).toFixed(1)}%)`);
    console.log(`  - Z BSR: ${stats.withBSR}/${stats.total} (${(stats.withBSR/stats.total*100).toFixed(1)}%)`);
    console.log(`  - Z BSR 30d: ${stats.withBSR30}/${stats.total} (${(stats.withBSR30/stats.total*100).toFixed(1)}%)`);
    console.log(`  - Z oceną: ${stats.withRating}/${stats.total} (${(stats.withRating/stats.total*100).toFixed(1)}%)`);
    console.log(`  - Z marką: ${stats.withBrand}/${stats.total} (${(stats.withBrand/stats.total*100).toFixed(1)}%)`);
    console.log(`  - Średnia cena: $${stats.avgPrice.toFixed(2)}`);
    console.log(`  - Średnie BSR: ${Math.round(stats.avgBSR)}\n`);
    
    // 3. Zapisz do bazy (jeśli nie dry-run)
    if (!CONFIG.dryRun) {
      console.log('[3/3] Zapisuję do bazy danych...');
      const supabase = initSupabase();
      
      if (!supabase) {
        console.log('  ⚠ Brak konfiguracji Supabase - pomijam zapis');
        return;
      }
      
      const startSave = Date.now();
      const result = await saveProductsToDatabase(products, supabase, {
        batchSize: 10,
        skipHistoryDuplicates: true,
        updateExisting: true,
        concurrencyLimit: 5
      });
      
      const saveTime = Date.now() - startSave;
      
      console.log(`  ✓ Zakończono w ${(saveTime / 1000).toFixed(1)}s\n`);
      console.log('Wyniki zapisu:');
      console.log(`  - Nowe: ${result.saved}`);
      console.log(`  - Zaktualizowane: ${result.updated}`);
      console.log(`  - Pominięte: ${result.skipped}`);
      console.log(`  - Błędy: ${result.failed}`);
      
      if (result.errors.length > 0) {
        console.log('\nBłędy:');
        result.errors.slice(0, 5).forEach(e => {
          console.log(`  - ${e.asin}: ${e.reason}`);
        });
        if (result.errors.length > 5) {
          console.log(`  ... i ${result.errors.length - 5} więcej`);
        }
      }
      
      // Analiza wydajności
      analyzeResults([result]);
      
    } else {
      console.log('[3/3] Tryb DRY RUN - pomijam zapis do bazy\n');
    }
    
    console.log('✅ Zakończono pomyślnie!');
    
  } catch (error) {
    console.error('\n❌ Błąd:', error);
    process.exit(1);
  }
}

// Pomoc
if (process.argv.includes('--help')) {
  console.log(`
Użycie: npx ts-node test-parser-local.ts [plik.html] [marketplace_id] [max_products] [opcje]

Argumenty:
  plik.html        Ścieżka do pliku HTML (domyślnie: "Best Sellers.html")
  marketplace_id   ID rynku: 1=US, 2=UK, itd. (domyślnie: 1)
  max_products     Maksymalna liczba produktów do sparsowania (domyślnie: wszystkie)

Opcje:
  --dry-run        Tylko parsuj, nie zapisuj do bazy
  --verbose        Pokaż szczegóły produktów
  --help           Pokaż tę pomoc

Przykłady:
  npx ts-node test-parser-local.ts
  npx ts-node test-parser-local.ts "sellers.html" 1 50 --verbose
  npx ts-node test-parser-local.ts --dry-run

Zmienne środowiskowe:
  NEXT_PUBLIC_SUPABASE_URL     URL Supabase
  SUPABASE_SERVICE_ROLE_KEY    Service role key
`);
  process.exit(0);
}

// Uruchom
main().catch(console.error); 