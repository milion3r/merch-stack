/**
 * MerchDominator Parser - Uproszczona wersja
 * ==========================================
 * 
 * Kompletny parser i saver w jednym pliku (~250 linii)
 * Prosty, niezawodny, łatwy w debugowaniu
 * 
 * Autor: Merch Nexus AI Team
 * Wersja: 3.0.0
 * Licencja: MIT
 */

import * as cheerio from 'cheerio';
import { z } from 'zod';

// PROSTA walidacja - permisywna, nie odrzuca danych
const ProductSchema = z.object({
  asin: z.string(),
  marketplace_id: z.number().default(1),
  title: z.string().nullable().default(null),
  price: z.number().nullable().default(null),
  currency_code: z.string().nullable().default(null),
  rating: z.number().nullable().default(null),
  reviews_count: z.number().nullable().default(null),
  bsr: z.number().nullable().default(null),
  bsr_30_days: z.number().nullable().default(null),
  product_url: z.string().nullable().default(null),
  image_urls: z.array(z.string()).default([]),
  bullet_points: z.array(z.string()).default([]),
  brand_name: z.string().nullable().default(null),
  product_type: z.string().nullable().default(null),
  publication_date: z.string().nullable().default(null),
  raw_data: z.record(z.any()).default({})
});

export type ProductData = z.infer<typeof ProductSchema>;

// GŁÓWNA FUNKCJA - parse + save w jednym
export async function parseAndSave(
  html: string, 
  supabase: any,
  options = { marketplace_id: 1, dry_run: false }
): Promise<{
  products: number;
  saved: number;
  errors: Array<{ index?: number; asin?: string; error: string }>;
}> {
  const { products, errors } = parseHtml(html, { marketplace_id: options.marketplace_id });

  // SAVE - prosty batch insert
  if (!options.dry_run && products.length > 0) {
    const saved = await saveBatch(products, supabase);
    return { products: products.length, saved, errors };
  }

  return { products: products.length, saved: 0, errors };
}

/**
 * Parsuje HTML i zwraca kompletne produkty (url, title, brand_name, bsr) oraz błędy
 */
export function parseHtml(
  html: string,
  options: { marketplace_id: number } = { marketplace_id: 1 }
): { products: ProductData[]; errors: Array<{ index?: number; asin?: string; error: string }> } {
  const $ = cheerio.load(html);
  const products: ProductData[] = [];
  const errors: Array<{ index?: number; error: string }> = [];
  const seenAsins = new Set<string>();

  // PARSE - prosty i niezawodny
  // Szerszy wybór kafelków: nie wymagamy data-asin na kontenerze
  const $cards = $('.card.ecommerce-card, .show-wrapper, .ecommerce-card, [data-product_id], [data-asin]');
  $cards.each((i: number, card: any) => {
    try {
      const $card = $(card);

      // Pomiń ukryte karty (modale/szablony)
      if (isHidden($card)) return;

      // ASIN - multiple fallbacks
      const asin = 
        $card.attr('data-asin') ||
        $card.find('[data-asin]').attr('data-asin') ||
        $card.find('.copy-product-asin').attr('data-asin') ||
        extractAsin($card.find('a[href*="/dp/"]').attr('href')) ||
        extractAsin($card.find('[id*="-asin"]').text()) ||
        extractAsin($card.html() || '');
      
      if (!asin) return; // Skip bez ASIN
      if (seenAsins.has(asin)) return; // Deduplikacja po ASIN
      seenAsins.add(asin);

      // Proste ekstrakcje z fallbacks
      const product = {
        asin,
        marketplace_id: options.marketplace_id,
        title: extractFirst($card, [
          'h6.item-name a',
          '[data-title]',
          '.title',
          'h5 .title',
          '.item-name'
        ]) || null,
        price: parseFloat(
          extractFirst($card, [
            'div[title="Price"] span',
            '.price',
            '[data-price]'
          ])?.replace(/[^0-9.,]/g, '').replace(',', '.') || ''
        ) || null,
        currency_code: detectCurrency(
          extractFirst($card, [
            'div[title="Price"] span',
            '.price',
            '[data-price]'
          ]) || ''
        ),
        rating: parseFloat(
          extractFirst($card, [
            'div[title="Ratings"] span',
            '.rating span',
            '[data-rating]'
          ]) || ''
        ) || null,
        reviews_count: parseInt(
          (extractFirst($card, [
            'div[title="Reviews"] span',
            '.reviews-count',
            '[data-reviews]'
          ]) || '').replace(/\D/g, '')
        ) || null,
        bsr: parseInt(
          (extractFirst($card, [
            'div[title="Current BSR"] span',
            '.bsr span',
            '[data-bsr]'
          ]) || '').replace(/,/g, '')
        ) || null,
        bsr_30_days: parseInt(
          (extractFirst($card, [
            '.average-bsr-30-days',
            'div[title="Average BSR over 30 days"] span',
            '[data-bsr-30]'
          ]) || '').replace(/,/g, '')
        ) || null,
        product_url: extractFirstAttr($card, [
          `a[href*="/dp/${asin}"]`,
          'a[href*="/dp/"]',
          'a[title="More Info"]'
        ], 'href') || `https://www.amazon.com/dp/${asin}`,
        image_urls: extractImages($card, $),
        bullet_points: $card.find('.item-bulletpoints li').map((_: number, el: any) => $(el).text().trim()).get(),
        brand_name: cleanBrand($card.find('.item-company, .brand, .brand-name').first().text()),
        product_type: $card.find('[data-product_type]').attr('data-product_type') || 't-shirt',
        publication_date: normalizeDate(
          extractFirst($card, [
            '.item-date-first-available span',
            '[title="Published Date"] span'
          ]) || ''
        ),
        raw_data: {
          html: $.html($card).substring(0, 1000)
        }
      };

      // Permisywna walidacja
      const validated = ProductSchema.parse(product);

      // Wymagana kompletność: url, title, bsr (brand i data mogą być puste)
      const isComplete = Boolean(
        validated.product_url &&
        validated.title &&
        validated.bsr !== null
      );
      if (!isComplete) {
        return; // pomiń niekompletne rekordy
      }

      products.push(validated);

    } catch (err) {
      errors.push({ index: i, error: String(err) });
    }
  });

  return { products, errors };
}

// Helper do wyciągania pierwszego niepustego tekstu
function extractFirst($el: any, selectors: string[]): string | null {
  for (const sel of selectors) {
    const text = $el.find(sel).first().text().trim();
    if (text) return text;
  }
  return null;
}

function extractFirstAttr($el: any, selectors: string[], attr: string): string | null {
  for (const sel of selectors) {
    const val = $el.find(sel).first().attr(attr);
    if (val) return val;
  }
  return null;
}

// PROSTE HELPERY - bez over-engineering
function extractAsin(text?: string): string | null {
  if (!text) return null;
  const match = text.match(/\b([A-Z0-9]{10})\b/);
  return match?.[1] || null;
}

function detectCurrency(text: string): string | null {
  // Map only to currencies allowed by DB constraint (USD/GBP/EUR)
  // Avoid misclassifying regional symbols like C$ / A$ (leave as null)
  if (text.includes('C$') || text.includes('A$')) return null;
  if (text.includes('£')) return 'GBP';
  if (text.includes('€')) return 'EUR';
  if (text.includes('$')) return 'USD';
  return null;
}

function cleanBrand(text: string | null): string | null {
  if (!text) return null;
  const cleaned = text.replace(/^By\s+/i, '').trim();
  return cleaned || null;
}

function normalizeDate(text: string | null): string | null {
  if (!text) return null;
  
  // ISO format już jest ok
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return text;
  
  // Prosty parser dla "Jul 18, 2025"
  const months: Record<string, number> = { 
    Jan:1, Feb:2, Mar:3, Apr:4, May:5, Jun:6, 
    Jul:7, Aug:8, Sep:9, Oct:10, Nov:11, Dec:12 
  };
  const match = text.match(/(\w{3})\s+(\d{1,2}),\s+(\d{4})/);
  if (match) {
    const [_, month, day, year] = match;
    const monthNum = months[month];
    if (monthNum) {
      return `${year}-${String(monthNum).padStart(2,'0')}-${day.padStart(2,'0')}`;
    }
  }
  return null;
}

function extractImages($card: any, $: cheerio.CheerioAPI): string[] {
  const images = new Set<string>();
  
  // Z background-image
  const bgStyle = $card.find('.item-img, [style*="background-image"]').attr('style') || '';
  const bgMatch = bgStyle.match(/url\(['"]?([^'"]+)['"]?\)/);
  if (bgMatch) images.add(bgMatch[1]);
  
  // Z data-url
  $card.find('[data-url]').each((_: number, el: any) => {
    const url = $(el).attr('data-url');
    if (url) images.add(url);
  });
  
  // Z img src
  $card.find('img[src]').each((_: number, el: any) => {
    const src = $(el).attr('src');
    if (src && !src.includes('placeholder')) images.add(src);
  });
  
  return Array.from(images);
}

function isHidden($card: any): boolean {
  // Sam element
  if ($card.is('.template, .hidden, .d-none')) return true;
  if ($card.attr('hidden') !== undefined) return true;
  if ($card.attr('aria-hidden') === 'true') return true;
  const style = ($card.attr('style') || '').toLowerCase();
  if (style.includes('display:none')) return true;

  // Rodzice
  const hiddenParent = $card.closest('.modal, .template, .hidden, .d-none, [hidden], [aria-hidden="true"], [style*="display:none"]');
  return hiddenParent && hiddenParent.length > 0;
}

// PROSTY BATCH SAVE - bez p-limit i skomplikowanych transakcji
async function saveBatch(products: ProductData[], supabase: any): Promise<number> {
  const BATCH_SIZE = 50;
  let saved = 0;

  try {
    // Odfiltruj już istniejące produkty (DB ma UNIQUE(asin) – nie po rynku)
    const uniqueAsins = [...new Set(products.map(p => p.asin))];
    const existingIdByAsin: Record<string, number> = {};
    if (uniqueAsins.length) {
      const { data: existing } = await supabase
        .from('products')
        .select('id, asin')
        .in('asin', uniqueAsins);
      if (existing) {
        for (const row of existing) {
          existingIdByAsin[row.asin] = row.id;
        }
      }
    }

    const newProducts = products.filter(p => !existingIdByAsin[p.asin]);
    if (newProducts.length === 0) return 0;

    // 1. Najpierw brands i types (unikalne)
    const uniqueBrands = [...new Set(newProducts.map(p => p.brand_name).filter(Boolean))] as string[];
    const uniqueTypes = [...new Set(newProducts.map(p => p.product_type).filter(Boolean))] as string[];

    if (uniqueBrands.length) {
      await supabase.from('brands')
        .upsert(uniqueBrands.map(name => ({ name })), { onConflict: 'name' });
    }

    if (uniqueTypes.length) {
      await supabase.from('product_types')
        .upsert(uniqueTypes.map(name => ({ name })), { onConflict: 'name' });
    }

    // 2. Cache dla ID
    const brandIds = await getCachedIds('brands', uniqueBrands, supabase);
    const typeIds = await getCachedIds('product_types', uniqueTypes, supabase);

    // 3. Produkty w batch'ach (tylko nowe)
    for (let i = 0; i < newProducts.length; i += BATCH_SIZE) {
      const batch = newProducts.slice(i, i + BATCH_SIZE);
      const productsToSave = batch.map(p => ({
        asin: p.asin,
        marketplace_id: p.marketplace_id,
        title: p.title,
        price: p.price,
        // Waluta: ogranicz do zgodnych z CHECK (USD/GBP/EUR); inne zostaw null
        currency_code: (p.currency_code === 'USD' || p.currency_code === 'GBP' || p.currency_code === 'EUR') ? p.currency_code : null,
        rating: p.rating,
        reviews_count: p.reviews_count,
        bsr: p.bsr,
        // DB kolumna na średni BSR to bsr_30_days_avg
        bsr_30_days_avg: p.bsr_30_days,
        bullet_points: p.bullet_points,
        images: p.image_urls,
        product_url: p.product_url,
        published_at: p.publication_date,
        raw_data: p.raw_data,
        brand_id: p.brand_name ? brandIds[p.brand_name] : null,
        product_type_id: p.product_type ? typeIds[p.product_type] : null,
        updated_at: new Date().toISOString()
      }));

      const { error } = await supabase.from('products')
        .insert(productsToSave);

      if (!error) saved += batch.length;
    }

    // 4. Historia: wpisy oparte o product_id i date (dla wszystkich sparsowanych produktów)
    const { data: allRows } = await supabase
      .from('products')
      .select('id, asin')
      .in('asin', uniqueAsins);
    const idByAsin: Record<string, number> = {};
    if (allRows) {
      for (const r of allRows) idByAsin[r.asin] = r.id;
    }

    const today = new Date().toISOString().slice(0, 10); // YYYY-MM-DD

    const bsrHistoriesAll: any[] = [];
    const priceHistoriesAll: any[] = [];
    const reviewHistoriesAll: any[] = [];

    for (const p of products) {
      const productId = idByAsin[p.asin];
      if (!productId) continue;
      if (p.bsr !== null) {
        bsrHistoriesAll.push({ product_id: productId, date: today, bsr: p.bsr });
      }
      if (p.price !== null) {
        const cc = (p.currency_code === 'USD' || p.currency_code === 'GBP' || p.currency_code === 'EUR') ? p.currency_code : null;
        priceHistoriesAll.push({ product_id: productId, date: today, price: p.price, currency_code: cc });
      }
      if (p.reviews_count !== null || p.rating !== null) {
        reviewHistoriesAll.push({ product_id: productId, date: today, reviews_count: p.reviews_count, rating: p.rating });
      }
    }

    if (bsrHistoriesAll.length) await supabase.from('bsr_history').insert(bsrHistoriesAll);
    if (priceHistoriesAll.length) await supabase.from('price_history').insert(priceHistoriesAll);
    if (reviewHistoriesAll.length) await supabase.from('review_history').insert(reviewHistoriesAll);

    return saved;

  } catch (error) {
    console.error('Save error:', error);
    return saved;
  }
}

// Prosty cache dla ID
async function getCachedIds(
  table: string, 
  names: string[], 
  supabase: any
): Promise<Record<string, number>> {
  if (!names.length) return {};
  
  const { data } = await supabase
    .from(table)
    .select('id, name')
    .in('name', names);
  
  const map: Record<string, number> = {};
  if (data) {
    for (const item of data) {
      map[item.name] = item.id;
    }
  }
  return map;
}

// Export dla kompatybilności wstecznej
export { parseAndSave as parseMerchDominatorHtml }; 