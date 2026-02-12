#!/usr/bin/env ts-node

/**
 * Split large HTML file into smaller chunks for parsing.
 * - Default target chunk size: 25 MB (approx, by characters)
 * - Tries to split at safe boundaries (</div>, </section>, </article>, </li>, newline)
 *
 * Usage:
 *   # pojedynczy plik
 *   ts-node scripts/split-html.ts --in input.html --out ./chunks --size 2MB
 *
 *   # tryb batch – konwencja katalogów:
 *   #   ToParsing/        → surowe pliki do podziału
 *   #   ToParsing/ReadyFiles → wynikowe kawałki
 *   #   Parseds/          → finalnie przetworzone przez parser
 *   ts-node scripts/split-html.ts --batch
 */

import * as fs from 'fs';
import * as path from 'path';

const DIRS = {
  TO_PARSING: path.resolve('C:/Users/user/Desktop/Main-Plan/mdparser/HTMLS/ToParsing'),
  READY_FILES: path.resolve('C:/Users/user/Desktop/Main-Plan/mdparser/HTMLS/ToParsing/ReadyFiles'),
  PARSEDS: path.resolve('C:/Users/user/Desktop/Main-Plan/mdparser/HTMLS/Parseds'),
};

type CliArgs = {
  inputPath: string;
  outputDir: string;
  sizeStr?: string; // e.g. "2MB", "500KB", "1500000"
  batch?: boolean;
};

function parseArgs(argv: string[]): CliArgs {
  const args: Record<string, string> = {};
  for (let i = 2; i < argv.length; i++) {
    const key = argv[i];
    const val = argv[i + 1];
    if (key === '--in' || key === '--input') {
      args.input = val;
      i++;
    } else if (key === '--out' || key === '--output') {
      args.output = val;
      i++;
    } else if (key === '--size') {
      args.size = val;
      i++;
    } else if (key === '--batch') {
      args.batch = 'true';
    }
  }
  if (args.batch) {
    return {
      inputPath: DIRS.TO_PARSING,
      outputDir: DIRS.READY_FILES,
      sizeStr: args.size,
      batch: true,
    };
  } else {
    if (!args.input || !args.output) {
      console.error('Usage: ts-node scripts/split-html.ts --in input.html --out ./chunks [--size 2MB]');
      console.error('   or: ts-node scripts/split-html.ts --batch');
      process.exit(1);
    }
    return {
      inputPath: path.resolve(args.input),
      outputDir: path.resolve(args.output),
      sizeStr: args.size,
      batch: false,
    };
  }
}

function parseSizeToChars(sizeStr?: string): number {
  if (!sizeStr) return 25 * 1024 * 1024; // default ~25MB (chars)
  const s = sizeStr.trim().toUpperCase();
  const mb = s.match(/^(\d+(?:\.\d+)?)\s*MB$/);
  if (mb) return Math.floor(parseFloat(mb[1]) * 1024 * 1024);
  const kb = s.match(/^(\d+(?:\.\d+)?)\s*KB$/);
  if (kb) return Math.floor(parseFloat(kb[1]) * 1024);
  const num = s.match(/^(\d+)$/);
  if (num) return parseInt(num[1], 10);
  return 25 * 1024 * 1024;
}

function findNiceSplitIndex(text: string, targetEnd: number): number {
  // Search backwards for a safe boundary near targetEnd
  const SEARCH_BACK = 12000; // chars
  const SEARCH_FWD = 2000;   // chars (in case boundary sits just ahead)
  const start = Math.max(0, targetEnd - SEARCH_BACK);
  const end = Math.min(text.length, targetEnd + SEARCH_FWD);
  const window = text.slice(start, end);

  const boundaries = ['</div>', '</section>', '</article>', '</li>', '\n'];
  let best = -1;
  for (const b of boundaries) {
    const idx = window.lastIndexOf(b);
    if (idx > best) best = idx + b.length;
  }
  if (best === -1) return targetEnd; // fallback: hard split
  return start + best;
}

function main() {
  const { inputPath, outputDir, sizeStr, batch } = parseArgs(process.argv);
  const maxChars = parseSizeToChars(sizeStr);

  if (batch) {
    if (!fs.existsSync(outputDir)) fs.mkdirSync(outputDir, { recursive: true });
    const entries = fs.readdirSync(inputPath).filter(f => f.toLowerCase().endsWith('.html'));
    console.log(`Batch mode: found ${entries.length} HTML files in ${inputPath}`);
    for (const file of entries) {
      try {
        const full = path.join(inputPath, file);
        const html = fs.readFileSync(full, 'utf8');
        let start = 0;
        let part = 1;
        const base = path.basename(full, path.extname(full));
        while (start < html.length) {
          const tentativeEnd = Math.min(html.length, start + maxChars);
          const end = tentativeEnd === html.length ? tentativeEnd : findNiceSplitIndex(html, tentativeEnd);
          const chunk = html.slice(start, end);
          const outFile = path.join(outputDir, `${base}_chunk_${String(part).padStart(3, '0')}.html`);
          fs.writeFileSync(outFile, chunk, 'utf8');
          console.log(`[OK] ${file} → ${path.basename(outFile)} (${chunk.length.toLocaleString()} chars)`);
          part += 1;
          start = end;
        }
      } catch (e) {
        console.error(`[ERR] Failed splitting ${file}:`, e);
      }
    }
    console.log('Batch done. Ready files:', outputDir);
  } else {
    const html = fs.readFileSync(inputPath, 'utf8');
    if (!fs.existsSync(outputDir)) fs.mkdirSync(outputDir, { recursive: true });

    let start = 0;
    let part = 1;
    const base = path.basename(inputPath, path.extname(inputPath));

    while (start < html.length) {
      const tentativeEnd = Math.min(html.length, start + maxChars);
      const end = tentativeEnd === html.length ? tentativeEnd : findNiceSplitIndex(html, tentativeEnd);
      const chunk = html.slice(start, end);
      const outFile = path.join(outputDir, `${base}_chunk_${String(part).padStart(3, '0')}.html`);
      fs.writeFileSync(outFile, chunk, 'utf8');
      console.log(`Wrote ${outFile} (${chunk.length.toLocaleString()} chars)`);
      part += 1;
      start = end;
    }

    console.log(`Done. Parts: ${part - 1}`);
  }
}

main();


