/**
 * HTML Chunker - Splits large HTML into manageable chunks for parser
 */

import * as cheerio from 'cheerio';
import type { AnyNode } from 'domhandler';

export interface ChunkOptions {
  maxChunkSize?: number; // in bytes (default: 500KB)
  preserveStructure?: boolean; // keep parent context
  selector?: string; // split by specific selector (e.g., ".product-item")
}

export interface HTMLChunk {
  index: number;
  html: string;
  size: number;
  elementCount: number;
  selector?: string;
}

export interface ChunkResult {
  chunks: HTMLChunk[];
  totalSize: number;
  originalSize: number;
  metadata: {
    totalChunks: number;
    avgChunkSize: number;
    strategy: string;
  };
}

export class HTMLChunker {
  private options: Required<ChunkOptions>;

  constructor(options: ChunkOptions = {}) {
    this.options = {
      maxChunkSize: options.maxChunkSize || 500 * 1024, // 500KB default
      preserveStructure: options.preserveStructure !== false,
      selector: options.selector || '',
    };
  }

  /**
   * Split HTML into chunks
   */
  async chunk(html: string): Promise<ChunkResult> {
    const originalSize = Buffer.byteLength(html, 'utf8');
    
    // Strategy 1: If selector provided, split by selector
    if (this.options.selector) {
      return this.chunkBySelector(html, originalSize);
    }

    // Strategy 2: If small enough, return as single chunk
    if (originalSize <= this.options.maxChunkSize) {
      return this.createSingleChunk(html, originalSize);
    }

    // Strategy 3: Split by semantic blocks (body > children)
    return this.chunkBySemanticBlocks(html, originalSize);
  }

  /**
   * Strategy 1: Split by CSS selector (e.g., product items)
   */
  private chunkBySelector(html: string, originalSize: number): ChunkResult {
    const $ = cheerio.load(html);
    const elements = $(this.options.selector);
    const chunks: HTMLChunk[] = [];
    let currentChunk: AnyNode[] = [];
    let currentSize = 0;

    elements.each((i, elem) => {
      const elemHtml = $.html(elem);
      const elemSize = Buffer.byteLength(elemHtml, 'utf8');

      // If single element exceeds limit, add it as separate chunk
      if (elemSize > this.options.maxChunkSize) {
        // Flush current chunk first
        if (currentChunk.length > 0) {
          chunks.push(this.createChunk(currentChunk, $, chunks.length));
          currentChunk = [];
          currentSize = 0;
        }
        // Add oversized element as single chunk
        chunks.push({
          index: chunks.length,
          html: elemHtml,
          size: elemSize,
          elementCount: 1,
          selector: this.options.selector,
        });
        return;
      }

      // If adding element exceeds limit, flush current chunk
      if (currentSize + elemSize > this.options.maxChunkSize && currentChunk.length > 0) {
        chunks.push(this.createChunk(currentChunk, $, chunks.length));
        currentChunk = [];
        currentSize = 0;
      }

      currentChunk.push(elem);
      currentSize += elemSize;
    });

    // Flush remaining
    if (currentChunk.length > 0) {
      chunks.push(this.createChunk(currentChunk, $, chunks.length));
    }

    return this.createResult(chunks, originalSize, 'selector');
  }

  /**
   * Strategy 2: Single chunk (HTML small enough)
   */
  private createSingleChunk(html: string, originalSize: number): ChunkResult {
    const chunk: HTMLChunk = {
      index: 0,
      html,
      size: originalSize,
      elementCount: 1,
    };

    return this.createResult([chunk], originalSize, 'single');
  }

  /**
   * Strategy 3: Split by semantic blocks (body children)
   */
  private chunkBySemanticBlocks(html: string, originalSize: number): ChunkResult {
    const $ = cheerio.load(html);
    const chunks: HTMLChunk[] = [];
    const bodyChildren = $('body > *');
    let currentChunk: AnyNode[] = [];
    let currentSize = 0;

    bodyChildren.each((i, elem) => {
      const elemHtml = $.html(elem);
      const elemSize = Buffer.byteLength(elemHtml, 'utf8');

      // If single element exceeds limit, split it further
      if (elemSize > this.options.maxChunkSize) {
        // Flush current chunk first
        if (currentChunk.length > 0) {
          chunks.push(this.createChunk(currentChunk, $, chunks.length));
          currentChunk = [];
          currentSize = 0;
        }

        // Split large element into sub-chunks
        const subChunks = this.splitLargeElement($, elem);
        chunks.push(...subChunks.map((sc, idx) => ({
          index: chunks.length + idx,
          html: sc,
          size: Buffer.byteLength(sc, 'utf8'),
          elementCount: 1,
        })));
        return;
      }

      // If adding element exceeds limit, flush current chunk
      if (currentSize + elemSize > this.options.maxChunkSize && currentChunk.length > 0) {
        chunks.push(this.createChunk(currentChunk, $, chunks.length));
        currentChunk = [];
        currentSize = 0;
      }

      currentChunk.push(elem);
      currentSize += elemSize;
    });

    // Flush remaining
    if (currentChunk.length > 0) {
      chunks.push(this.createChunk(currentChunk, $, chunks.length));
    }

    return this.createResult(chunks, originalSize, 'semantic');
  }

  /**
   * Split oversized element into smaller pieces
   */
  private splitLargeElement($: cheerio.CheerioAPI, elem: AnyNode): string[] {
    const chunks: string[] = [];
    const children = $(elem).children();

    if (children.length === 0) {
      // No children - split by text nodes (last resort)
      const text = $(elem).text();
      const chunkSize = Math.floor(this.options.maxChunkSize / 2); // text is smaller
      for (let i = 0; i < text.length; i += chunkSize) {
        const chunk = text.slice(i, i + chunkSize);
        chunks.push(`<div>${chunk}</div>`);
      }
    } else {
      // Has children - split by children
      let currentChunk: AnyNode[] = [];
      let currentSize = 0;

      children.each((i, child) => {
        const childHtml = $.html(child);
        const childSize = Buffer.byteLength(childHtml, 'utf8');

        if (currentSize + childSize > this.options.maxChunkSize && currentChunk.length > 0) {
          const chunkHtml = currentChunk.map(c => $.html(c)).join('');
          chunks.push(this.wrapChunk($, elem, chunkHtml));
          currentChunk = [];
          currentSize = 0;
        }

        currentChunk.push(child);
        currentSize += childSize;
      });

      if (currentChunk.length > 0) {
        const chunkHtml = currentChunk.map(c => $.html(c)).join('');
        chunks.push(this.wrapChunk($, elem, chunkHtml));
      }
    }

    return chunks;
  }

  /**
   * Wrap chunk content with parent context
   */
  private wrapChunk($: cheerio.CheerioAPI, parent: AnyNode, content: string): string {
    if (!this.options.preserveStructure) {
      return content;
    }

    const tagName = $(parent).prop('tagName')?.toLowerCase() || 'div';
    const classes = $(parent).attr('class');
    const id = $(parent).attr('id');

    let wrapper = `<${tagName}`;
    if (id) wrapper += ` id="${id}"`;
    if (classes) wrapper += ` class="${classes}"`;
    wrapper += `>${content}</${tagName}>`;

    return wrapper;
  }

  /**
   * Create chunk from elements
   */
  private createChunk(
    elements: AnyNode[],
    $: cheerio.CheerioAPI,
    index: number
  ): HTMLChunk {
    const html = elements.map(e => $.html(e)).join('\n');
    return {
      index,
      html,
      size: Buffer.byteLength(html, 'utf8'),
      elementCount: elements.length,
    };
  }

  /**
   * Create final result
   */
  private createResult(chunks: HTMLChunk[], originalSize: number, strategy: string): ChunkResult {
    const totalSize = chunks.reduce((sum, c) => sum + c.size, 0);
    const avgChunkSize = chunks.length > 0 ? Math.floor(totalSize / chunks.length) : 0;

    return {
      chunks,
      totalSize,
      originalSize,
      metadata: {
        totalChunks: chunks.length,
        avgChunkSize,
        strategy,
      },
    };
  }

  /**
   * Utility: Get optimal selector for HTML
   */
  static async detectOptimalSelector(html: string): Promise<string | null> {
    const $ = cheerio.load(html);
    
    // Common product/item selectors
    const candidates = [
      '.product-item',
      '.product',
      '[data-component-type="s-search-result"]', // Amazon
      '.s-result-item',
      'article',
      '.item',
      'li[data-item]',
    ];

    for (const selector of candidates) {
      const elements = $(selector);
      if (elements.length > 5) { // At least 5 items
        return selector;
      }
    }

    return null;
  }
}

/**
 * CLI usage
 */
if (require.main === module) {
  const fs = require('fs').promises;
  
  (async () => {
    const args = process.argv.slice(2);
    if (args.length === 0) {
      console.log('Usage: node chunker.js <input.html> [options]');
      console.log('Options:');
      console.log('  --max-size <bytes>    Max chunk size (default: 512000)');
      console.log('  --selector <css>      Split by CSS selector');
      console.log('  --no-structure        Don\'t preserve parent context');
      console.log('  --detect              Auto-detect optimal selector');
      process.exit(1);
    }

    const inputFile = args[0];
    const maxSize = args.includes('--max-size') 
      ? parseInt(args[args.indexOf('--max-size') + 1]) 
      : 512000;
    const selector = args.includes('--selector') 
      ? args[args.indexOf('--selector') + 1] 
      : '';
    const preserveStructure = !args.includes('--no-structure');
    const autoDetect = args.includes('--detect');

    const html = await fs.readFile(inputFile, 'utf8');

    let finalSelector = selector;
    if (autoDetect && !selector) {
      console.log('🔍 Auto-detecting optimal selector...');
      finalSelector = await HTMLChunker.detectOptimalSelector(html) || '';
      if (finalSelector) {
        console.log(`✅ Detected selector: ${finalSelector}`);
      } else {
        console.log('⚠️  No optimal selector found, using semantic split');
      }
    }

    const chunker = new HTMLChunker({
      maxChunkSize: maxSize,
      selector: finalSelector,
      preserveStructure,
    });

    console.log('📦 Chunking HTML...');
    const result = await chunker.chunk(html);

    console.log('\n📊 Results:');
    console.log(`  Strategy: ${result.metadata.strategy}`);
    console.log(`  Original size: ${(result.originalSize / 1024).toFixed(2)} KB`);
    console.log(`  Total chunks: ${result.metadata.totalChunks}`);
    console.log(`  Avg chunk size: ${(result.metadata.avgChunkSize / 1024).toFixed(2)} KB`);
    console.log(`  Total size: ${(result.totalSize / 1024).toFixed(2)} KB`);

    // Save chunks
    const outputDir = inputFile.replace('.html', '_chunks');
    await fs.mkdir(outputDir, { recursive: true });

    for (const chunk of result.chunks) {
      const filename = `${outputDir}/chunk_${chunk.index.toString().padStart(3, '0')}.html`;
      await fs.writeFile(filename, chunk.html);
    }

    console.log(`\n✅ Saved ${result.chunks.length} chunks to: ${outputDir}/`);
  })().catch(err => {
    console.error('❌ Error:', err.message);
    process.exit(1);
  });
}
