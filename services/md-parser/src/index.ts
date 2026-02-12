/**
 * MerchDominator Parser - Export główny
 * =====================================
 * 
 * Uproszczony parser w jednym pliku
 * 
 * Autor: Merch Nexus AI Team
 * Wersja: 3.0.0
 * Licencja: MIT
 */

// Export wszystkich funkcji z uproszczonego parsera
export {
  parseAndSave,
  parseMerchDominatorHtml,
  ProductData
} from './mdparser';

export { getSupabaseClient } from './supabase';

// Wersja biblioteki
export const version = '3.0.0'; 