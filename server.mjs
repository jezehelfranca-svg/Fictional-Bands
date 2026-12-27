import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const ROOT_DIR = path.dirname(fileURLToPath(import.meta.url));
const ARCHIVE_DIR = path.join(ROOT_DIR, 'archive');
const CONFIG_PATH = path.join(ROOT_DIR, 'firebase-applet-config.json');
const parsedPort = Number(process.env.PORT);
const PORT = Number.isInteger(parsedPort) && parsedPort > 0 && parsedPort <= 65535 ? parsedPort : 8080;

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.txt': 'text/plain; charset=utf-8',
};

const COMPRESSIBLE = new Set(['.html', '.js', '.mjs', '.css', '.json', '.svg', '.txt']);

const cspCache = new Map(); // filePath -> { mtimeMs, csp }

function computeInlineScriptHashes(htmlText) {
  const hashes = [];
  const scriptRe = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi;
  let match;
  while ((match = scriptRe.exec(htmlText)) !== null) {
    const attrs = match[1] || '';
    if (/\bsrc\s*=/i.test(attrs)) continue;
    const body = match[2] || '';
    const digest = createHash('sha256').update(body, 'utf8').digest('base64');
    hashes.push(`'sha256-${digest}'`);
  }
  return hashes.join(' ');
}

function getCspHeader(filePath, mtimeMs) {
  const cached = cspCache.get(filePath);
  if (cached && cached.mtimeMs === mtimeMs) return cached.csp;
  let scriptHashes = '';
  try {
    const html = fs.readFileSync(filePath, 'utf8');
    scriptHashes = computeInlineScriptHashes(html);
  } catch {
    scriptHashes = '';
  }
  const scriptSrc = scriptHashes
    ? `'self' ${scriptHashes} https://apis.google.com`
    : `'self' https://apis.google.com`;
  const csp = [
    "default-src 'self'",
    `script-src ${scriptSrc}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: https://www.google.com",
    "font-src 'self'",
    "connect-src 'self' https://firestore.googleapis.com https://identitytoolkit.googleapis.com https://securetoken.googleapis.com https://apis.google.com",
    'frame-src https://suno.com https://gen-lang-client-0740635133.firebaseapp.com https://accounts.google.com',
    "media-src 'none'",
    "object-src 'none'",
    "worker-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join('; ');
  cspCache.set(filePath, { mtimeMs, csp });
  return csp;
}

function securityHeaders(req, includeCsp, filePath, mtimeMs) {
  const headers = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Cross-Origin-Opener-Policy': 'same-origin-allow-popups',
    'Referrer-Policy': 'strict-origin-when-cross-origin',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=(), usb=()',
  };
  if (String(req.headers['x-forwarded-proto'] || '').toLowerCase() === 'https') {
    headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains';
  }
  if (includeCsp && filePath) {
    headers['Content-Security-Policy'] = getCspHeader(filePath, mtimeMs);
  }
  return headers;
}

function sendFile(req, res, filePath, cacheControl, includeCsp = false) {
  if (filePath.includes('\0')) {
    res.writeHead(400, { 'Content-Type': 'text/plain; charset=utf-8', 'X-Content-Type-Options': 'nosniff' });
    res.end('Bad request');
    return;
  }
  fs.stat(filePath, (err, stat) => {
    if (err || !stat.isFile()) {
      res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8', 'X-Content-Type-Options': 'nosniff' });
      res.end('Not found');
      return;
    }
    const ext = path.extname(filePath).toLowerCase();
    const contentType = MIME[ext] || 'application/octet-stream';
    const etag = `W/"${stat.size}-${Math.trunc(stat.mtimeMs)}"`;
    const headers = {
      'Content-Type': contentType,
      'Cache-Control': cacheControl,
      ETag: etag,
      ...securityHeaders(req, includeCsp, filePath, stat.mtimeMs),
    };
    const ifNoneMatch = String(req.headers['if-none-match'] || '');
    if (ifNoneMatch && ifNoneMatch.split(',').map((s) => s.trim()).includes(etag)) {
      res.writeHead(304, headers);
      res.end();
      return;
    }
    if (req.method === 'HEAD') {
      res.writeHead(200, headers);
      res.end();
      return;
    }
    const acceptGzip = /\bgzip\b/i.test(String(req.headers['accept-encoding'] || ''));
    const stream = fs.createReadStream(filePath);
    stream.on('error', () => {
      if (res.headersSent) {
        res.destroy();
      } else {
        res.writeHead(500, { 'Content-Type': 'text/plain; charset=utf-8', 'X-Content-Type-Options': 'nosniff' });
        res.end('Internal server error');
      }
    });
    if (acceptGzip && COMPRESSIBLE.has(ext) && stat.size > 1024) {
      headers['Content-Encoding'] = 'gzip';
      headers['Vary'] = 'Accept-Encoding';
      res.writeHead(200, headers);
      stream.pipe(zlib.createGzip()).pipe(res);
    } else {
      headers['Content-Length'] = stat.size;
      res.writeHead(200, headers);
      stream.pipe(res);
    }
  });
}

const server = http.createServer((req, res) => {
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.writeHead(405, { 'Content-Type': 'text/plain; charset=utf-8', 'X-Content-Type-Options': 'nosniff' });
    res.end('Method not allowed');
    return;
  }

  let reqUrl;
  let pathname = '/';
  try {
    reqUrl = new URL(req.url || '/', 'http://localhost');
    pathname = decodeURIComponent(reqUrl.pathname);
  } catch {
    res.writeHead(400, { 'Content-Type': 'text/plain; charset=utf-8', 'X-Content-Type-Options': 'nosniff' });
    res.end('Bad request');
    return;
  }

  if (pathname.includes('\0')) {
    res.writeHead(400, { 'Content-Type': 'text/plain; charset=utf-8', 'X-Content-Type-Options': 'nosniff' });
    res.end('Bad request');
    return;
  }

  if (pathname === '/healthz') {
    res.writeHead(200, {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      'X-Content-Type-Options': 'nosniff',
    });
    res.end(JSON.stringify({ ok: true }));
    return;
  }

  if (pathname === '/firebase-applet-config.json') {
    sendFile(req, res, CONFIG_PATH, 'no-cache', false);
    return;
  }

  const relPath = pathname === '/' ? 'index.html' : pathname.replace(/^\/+/, '');
  const segments = relPath.split(/[\\/]+/);
  if (segments.some((seg) => seg.startsWith('.'))) {
    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8', 'X-Content-Type-Options': 'nosniff' });
    res.end('Not found');
    return;
  }
  const resolved = path.resolve(ARCHIVE_DIR, relPath);
  const archivePrefix = ARCHIVE_DIR.endsWith(path.sep) ? ARCHIVE_DIR : ARCHIVE_DIR + path.sep;
  if (resolved !== ARCHIVE_DIR && !resolved.startsWith(archivePrefix)) {
    res.writeHead(403, { 'Content-Type': 'text/plain; charset=utf-8', 'X-Content-Type-Options': 'nosniff' });
    res.end('Forbidden');
    return;
  }

  const ext = path.extname(resolved).toLowerCase();
  const isChunk = resolved.includes(`${path.sep}chunks${path.sep}`);
  const hasVersionParam = reqUrl.searchParams.has('v');
  const cacheControl = isChunk
    ? (hasVersionParam ? 'public, max-age=31536000, immutable' : 'public, max-age=3600')
    : (ext === '.html' || ext === '.json' ? 'no-cache' : 'public, max-age=300');
  sendFile(req, res, resolved, cacheControl, ext === '.html');
});

server.listen(PORT, '0.0.0.0', () => {
  console.log(`Fictional-Bands Archive server listening on :${PORT}`);
});
