/**
 * MerchDominator API - Endpoint parsera
 * ====================================
 * 
 * API endpoint do parsowania HTML z merchdominator.com i zapisu do bazy danych.
 * Implementacja w Next.js App Router.
 * 
 * Autor: Merch Nexus AI Team
 * Wersja: 2.0.0
 * Licencja: MIT
 */

import { NextRequest, NextResponse } from 'next/server';
import { createClient } from '@supabase/supabase-js';
import { parseMerchDominatorHtml } from '../../parser';
import { saveProductsToDatabase } from '../../database';
import { z } from 'zod';

/**
 * Schema walidacji dla request body
 * Definiuje wymagane pola i ich typy
 */
const RequestSchema = z.object({
  /** Surowy HTML do sparsowania */
  html: z.string().min(100),
  /** ID rynku (1=US, 2=UK, itd.) */
  marketplace_id: z.number().int().positive(),
  /** Opcje konfiguracyjne */
  options: z.object({
    max_products: z.number().int().positive().optional(),
    batch_size: z.number().int().positive().max(50).optional(),
    dry_run: z.boolean().optional(),
    capture_html: z.boolean().optional()
  }).optional()
});

/**
 * Inicjalizacja klienta Supabase z uprawnieniami service role
 * Używa zmiennych środowiskowych do konfiguracji
 * 
 * @returns Skonfigurowany klient Supabase
 */
function getSupabaseAdmin() {
  const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const supabaseServiceKey = process.env.SUPABASE_SERVICE_ROLE_KEY;
  
  if (!supabaseUrl || !supabaseServiceKey) {
    throw new Error('Brak konfiguracji Supabase (URL lub Service Key)');
  }
  
  return createClient(supabaseUrl, supabaseServiceKey, {
    auth: {
      autoRefreshToken: false,
      persistSession: false
    }
  });
}

/**
 * Handler dla zapytań POST
 * Parsuje HTML i zapisuje produkty do bazy danych
 * 
 * @param request - Obiekt zapytania Next.js
 * @returns Odpowiedź JSON z wynikami operacji
 */
export async function POST(request: NextRequest) {
  try {
    // 1. Walidacja request body za pomocą Zod
    const body = await request.json();
    const validatedData = RequestSchema.parse(body);
    
    // 2. Parsowanie HTML do obiektów produktów
    console.log('[API] Rozpoczynam parsowanie HTML...');
    const products = parseMerchDominatorHtml(validatedData.html, {
      marketplace_id: validatedData.marketplace_id,
      max_products: validatedData.options?.max_products,
      capture_html: validatedData.options?.capture_html ?? false,
      strict_mode: false
    });
    
    // 3. Sprawdź czy udało się znaleźć produkty
    if (products.length === 0) {
      return NextResponse.json({
        success: false,
        error: 'Nie znaleziono produktów w dostarczonym HTML'
      }, { status: 400 });
    }
    
    console.log(`[API] Znaleziono ${products.length} produktów`);
    
    // 4. Zapis do bazy danych
    const supabase = getSupabaseAdmin();
    const saveResult = await saveProductsToDatabase(products, supabase, {
      batchSize: validatedData.options?.batch_size ?? 10,
      dryRun: validatedData.options?.dry_run ?? false,
      skipHistoryDuplicates: true,
      updateExisting: true,
      concurrencyLimit: 5
    });
    
    // 5. Przygotowanie odpowiedzi JSON
    const response = {
      success: true,
      summary: {
        parsed: products.length,
        saved: saveResult.saved,
        updated: saveResult.updated,
        skipped: saveResult.skipped,
        failed: saveResult.failed,
        duration_ms: saveResult.performance.totalTime
      },
      // Skrócona reprezentacja produktów
      products: products.map(p => ({
        asin: p.asin,
        title: p.title,
        price: p.price,
        bsr: p.bsr,
        rating: p.rating,
        reviews_count: p.reviews_count
      })),
      // Załącz błędy tylko jeśli wystąpiły
      errors: saveResult.errors.length > 0 ? saveResult.errors : undefined,
      metadata: {
        marketplace_id: validatedData.marketplace_id,
        scraped_at: new Date().toISOString(),
        avg_time_per_product_ms: Math.round(saveResult.performance.avgTimePerProduct)
      }
    };
    
    return NextResponse.json(response);
    
  } catch (error) {
    console.error('[API] Błąd:', error);
    
    // Obsługa błędów walidacji Zod
    if (error instanceof z.ZodError) {
      return NextResponse.json({
        success: false,
        error: 'Nieprawidłowe dane wejściowe',
        details: error.errors
      }, { status: 400 });
    }
    
    // Obsługa pozostałych błędów
    return NextResponse.json({
      success: false,
      error: error instanceof Error ? error.message : 'Nieznany błąd serwera'
    }, { status: 500 });
  }
}

/**
 * Handler dla zapytań GET
 * Udostępnia dokumentację API i health check
 * 
 * @param request - Obiekt zapytania Next.js
 * @returns Odpowiedź JSON z dokumentacją lub statusem
 */
export async function GET(request: NextRequest) {
  const searchParams = request.nextUrl.searchParams;
  const test = searchParams.get('test');
  
  // Health check endpoint
  if (test === 'health') {
    return NextResponse.json({
      status: 'ok',
      service: 'merchdominator-parser',
      version: '2.0',
      timestamp: new Date().toISOString()
    });
  }
  
  // Dokumentacja API
  return NextResponse.json({
    endpoints: {
      POST: {
        description: 'Parsuj HTML i zapisz produkty do bazy',
        body: {
          html: 'string (required)',
          marketplace_id: 'number (required)',
          options: {
            max_products: 'number (optional)',
            batch_size: 'number (optional, max 50)',
            dry_run: 'boolean (optional)',
            capture_html: 'boolean (optional)'
          }
        }
      },
      GET: {
        '/api/scraper/parse?test=health': 'Health check'
      }
    }
  });
} 