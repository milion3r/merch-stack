/**
 * Parser Service - Standalone HTTP Server
 * Exposes MerchDominator parser as REST API for ScrapeCraft
 */

import { createServer, IncomingMessage, ServerResponse } from 'http';
import { parseAndSave, parseHtml } from './mdparser';

const PORT = process.env.PORT || 8091;

interface ParseRequest {
  html: string;
  marketplace_id?: number;
  dry_run?: boolean;
  supabase?: {
    url: string;
    key: string;
  };
}

// Simple CORS helper
function setCors(res: ServerResponse) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'POST, GET, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');
}

// Parse JSON body
async function parseBody(req: IncomingMessage): Promise<any> {
  return new Promise((resolve, reject) => {
    let body = '';
    req.on('data', chunk => body += chunk.toString());
    req.on('end', () => {
      try {
        resolve(JSON.parse(body));
      } catch (err) {
        reject(err);
      }
    });
    req.on('error', reject);
  });
}

// Parse multipart/form-data
async function parseMultipart(req: IncomingMessage): Promise<{ file?: string; options?: any }> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on('data', chunk => chunks.push(chunk));
    req.on('end', () => {
      try {
        const buffer = Buffer.concat(chunks);
        const boundary = req.headers['content-type']?.split('boundary=')[1];
        if (!boundary) {
          reject(new Error('No boundary in multipart'));
          return;
        }

        const parts = buffer.toString().split(`--${boundary}`);
        let fileContent = '';
        let options: any = {};

        for (const part of parts) {
          if (part.includes('Content-Disposition: form-data; name="file"')) {
            // Extract file content (after double newline)
            const contentStart = part.indexOf('\r\n\r\n') + 4;
            const contentEnd = part.lastIndexOf('\r\n');
            if (contentStart > 3 && contentEnd > contentStart) {
              fileContent = part.substring(contentStart, contentEnd);
            }
          } else if (part.includes('Content-Disposition: form-data; name="options"')) {
            const contentStart = part.indexOf('\r\n\r\n') + 4;
            const contentEnd = part.lastIndexOf('\r\n');
            if (contentStart > 3 && contentEnd > contentStart) {
              try {
                options = JSON.parse(part.substring(contentStart, contentEnd));
              } catch {}
            }
          }
        }

        resolve({ file: fileContent, options });
      } catch (err) {
        reject(err);
      }
    });
    req.on('error', reject);
  });
}

// Main request handler
async function handleRequest(req: IncomingMessage, res: ServerResponse) {
  setCors(res);

  // OPTIONS preflight
  if (req.method === 'OPTIONS') {
    res.writeHead(200);
    res.end();
    return;
  }

  // Health check
  if (req.url === '/health' && req.method === 'GET') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ status: 'healthy', service: 'parser' }));
    return;
  }

  // Parse endpoint
  if (req.url === '/api/parse' && req.method === 'POST') {
    try {
      const contentType = req.headers['content-type'] || '';
      let html = '';
      let marketplace_id = 1;
      let dry_run = false;

      // Handle multipart/form-data (file upload)
      if (contentType.includes('multipart/form-data')) {
        const { file, options } = await parseMultipart(req);
        if (!file) {
          res.writeHead(400, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ error: 'Missing file' }));
          return;
        }
        html = file;
        if (options) {
          marketplace_id = options.marketplace_id || 1;
          dry_run = options.dry_run || false;
        }
      } 
      // Handle application/json
      else {
        const body = await parseBody(req) as ParseRequest;
        if (!body.html) {
          res.writeHead(400, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ error: 'Missing html field' }));
          return;
        }
        html = body.html;
        marketplace_id = body.marketplace_id || 1;
        dry_run = body.dry_run || false;
      }

      // Get Supabase credentials from env
      const supabaseUrl = process.env.SUPABASE_URL || process.env.NEXT_PUBLIC_SUPABASE_URL;
      const supabaseKey = process.env.SUPABASE_SERVICE_ROLE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;

      // Parse + Save to Supabase (always save if credentials available)
      if (supabaseUrl && supabaseKey && !dry_run) {
        const { createClient } = await import('@supabase/supabase-js');
        const supabase = createClient(supabaseUrl, supabaseKey);
        
        const result = await parseAndSave(html, supabase, {
          marketplace_id,
          dry_run: false
        });

        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({
          success: true,
          ...result
        }));
      } 
      // Dry run (parse only)
      else {
        const { products, errors } = parseHtml(html, { marketplace_id });
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({
          success: true,
          products: products.length,
          saved: 0,
          errors,
          data: products
        }));
      }

    } catch (error: any) {
      console.error('Parse error:', error);
      res.writeHead(500, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({
        success: false,
        error: error.message
      }));
    }
    return;
  }

  // 404
  res.writeHead(404, { 'Content-Type': 'application/json' });
  res.end(JSON.stringify({ error: 'Not found' }));
}

// Start server
const server = createServer(handleRequest);

server.listen(PORT, () => {
  console.log(`🚀 Parser service running on port ${PORT}`);
  console.log(`📊 Health check: http://localhost:${PORT}/health`);
  console.log(`🔍 Parse API: POST http://localhost:${PORT}/api/parse`);
});

// Graceful shutdown
process.on('SIGTERM', () => {
  console.log('SIGTERM signal received: closing HTTP server');
  server.close(() => {
    console.log('HTTP server closed');
  });
});
