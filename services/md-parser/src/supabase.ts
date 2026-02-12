import { createClient, SupabaseClient } from '@supabase/supabase-js';

/**
 * Tworzy klienta Supabase na podstawie zmiennych środowiskowych.
 * Priorytet:
 * 1) SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY (pełne uprawnienia serwerowe)
 * 2) NEXT_PUBLIC_SUPABASE_URL + NEXT_PUBLIC_SUPABASE_ANON_KEY (fallback tylko do odczytu lub jeśli masz polityki na INSERT)
 */
export function getSupabaseClient(): SupabaseClient {
  const url = process.env.SUPABASE_URL || process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;

  if (!url || !key) {
    throw new Error('Brak SUPABASE_URL/NEXT_PUBLIC_SUPABASE_URL lub SUPABASE_SERVICE_ROLE_KEY/NEXT_PUBLIC_SUPABASE_ANON_KEY w env.');
  }

  return createClient(url, key, {
    auth: { persistSession: false },
  });
}


