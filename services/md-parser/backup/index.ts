/**
 * MerchDominator Parser
 * ====================
 * 
 * Biblioteka do parsowania HTML z merchdominator.com i zapisu do bazy danych Supabase.
 * 
 * Eksportuje główne funkcje i typy potrzebne do pracy z parserem.
 * 
 * Autor: Merch Nexus AI Team
 * Wersja: 2.0.0
 * Licencja: MIT
 */

// Eksportuj główne moduły
export { parseMerchDominatorHtml, ProductData, ParserOptions } from './parser';
export {
  saveProductsToDatabase,
  analyzeResults,
  SaveResult,
  SaveOptions
} from './database';

// Wersja biblioteki
export const version = '2.0.0';

/**
 * Główna funkcja dla wygodnego użycia parsera
 * Łączy parsowanie i zapis w jednej funkcji
 * 
 * @param html - Surowy HTML z merchdominator.com
 * @param options - Opcje parsowania i zapisu
 * @param supabase - Klient Supabase (opcjonalny)
 * @returns Wynik operacji parsowania i zapisu
 */
export async function parseAndSave(
  html: string,
  options: {
    marketplace_id: number;
    max_products?: number;
    batchSize?: number;
    dryRun?: boolean;
    updateExisting?: boolean;
    capture_html?: boolean;
  },
  supabase?: any
) {
  const { parseMerchDominatorHtml } = require('./parser');
  const { saveProductsToDatabase } = require('./database');

  // Parsuj HTML
  const products = parseMerchDominatorHtml(html, {
    marketplace_id: options.marketplace_id,
    max_products: options.max_products,
    capture_html: options.capture_html || false,
    strict_mode: false,
  });

  // Jeśli brak klienta Supabase lub tryb dry-run, zwróć tylko produkty
  if (!supabase || options.dryRun) {
    return {
      parsed: products.length,
      products,
      dryRun: true,
    };
  }

  // Zapisz do bazy danych
  const saveResult = await saveProductsToDatabase(products, supabase, {
    batchSize: options.batchSize || 10,
    dryRun: options.dryRun || false,
    skipHistoryDuplicates: true,
    updateExisting: options.updateExisting !== false,
    concurrencyLimit: 5,
  });

  return {
    parsed: products.length,
    products,
    saved: saveResult.saved,
    updated: saveResult.updated,
    skipped: saveResult.skipped,
    failed: saveResult.failed,
    errors: saveResult.errors,
    performance: saveResult.performance,
  };
} 