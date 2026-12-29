import { afterEach, describe, expect, it } from 'vitest';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { getApiBaseUrl, resolveApiUrl, resolveWebSocketUrl } from '../api-resolver.js';

// Remote access through the private HTTPS reverse proxy (Tailscale) and from Safari on iPhone: same-origin requests, wss from an https page, no hard-coded origins,
// no credential ever placed in a URL. The Ubuntu relay configuration is not touched; this only proves the application is compatible with it.

const realWindow = globalThis.window;
const at = (protocol, host, config) => { globalThis.window = { location: { protocol, host }, __PEZ_CONFIG__: config }; };
afterEach(() => { globalThis.window = realWindow; });

describe('addresses behind the private HTTPS proxy', () => {
  it('keeps API requests same-origin and relative', () => {
    at('https:', 'home-panel.tail1926e4.ts.net');
    expect(getApiBaseUrl()).toBe('');
    expect(resolveApiUrl('/api/research/campaign/summary')).toBe('/api/research/campaign/summary');
  });

  it('opens a secure WebSocket from an https page and a plain one from the LAN page', () => {
    at('https:', 'home-panel.tail1926e4.ts.net');
    expect(resolveWebSocketUrl('/ws')).toBe('wss://home-panel.tail1926e4.ts.net/ws');
    at('http:', '192.168.1.97:5001');
    expect(resolveWebSocketUrl('/ws')).toBe('ws://192.168.1.97:5001/ws');
  });

  it('never downgrades: an http base on an https page is not manufactured by the resolver', () => {
    at('https:', 'home-panel.tail1926e4.ts.net');
    expect(resolveWebSocketUrl('/ws/market').startsWith('wss://')).toBe(true);
    expect(resolveApiUrl('api/research/status')).toBe('api/research/status');
  });

  it('honours an explicitly configured base without altering its scheme', () => {
    at('https:', 'home-panel.tail1926e4.ts.net', { apiBaseUrl: 'https://home-panel.tail1926e4.ts.net/' });
    expect(resolveApiUrl('/api/research/status')).toBe('https://home-panel.tail1926e4.ts.net/api/research/status');
    expect(resolveWebSocketUrl('/ws')).toBe('wss://home-panel.tail1926e4.ts.net/ws');
  });
});

const SRC = new URL('../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
const walk = (dir, out = []) => {
  for (const f of readdirSync(dir)) {
    if (f === 'node_modules' || f === '__tests__') continue;
    const p = join(dir, f);
    if (statSync(p).isDirectory()) walk(p, out); else if (p.endsWith('.js')) out.push(p);
  }
  return out;
};

describe('source never hard-codes an origin or puts a credential in a URL', () => {
  const files = walk(SRC);
  it('has no localhost, loopback, LAN or insecure absolute URL in application code', () => {
    const offenders = [];
    for (const f of files) {
      const text = readFileSync(f, 'utf8');
      for (const m of text.matchAll(/(["'`])((?:https?|wss?):\/\/[^"'`\s]+)\1/g)) {
        const u = m[2];
        if (/w3\.org|^https:\/\/(?:github|docs|developer)\b|schemas\.|\$\{/.test(u)) continue;
        if (/^https:\/\/(?:api\.hyperliquid|api-ui\.hyperliquid|api\.hyperliquid-testnet|stats-data|api\.bybit|stream\.bybit|api\.binance|fapi\.binance|wss?:\/\/stream)/.test(u)) continue;
        offenders.push(`${f.slice(SRC.length)}: ${u}`);
      }
      if (/localhost|127\.0\.0\.1|192\.168\./.test(text.replace(/\/\/.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, ''))) offenders.push(`${f.slice(SRC.length)}: loopback or LAN address`);
    }
    expect(offenders).toEqual([]);
  });

  it('never sends the API token in a query string', () => {
    const offenders = files.filter((f) => /[?&](?:api_?)?token=/i.test(readFileSync(f, 'utf8')));
    expect(offenders.map((f) => f.slice(SRC.length))).toEqual([]);
  });
});

describe('page shell for the iPhone home screen', () => {
  const html = readFileSync(new URL('../../../index.html', import.meta.url), 'utf8');
  it('declares a viewport, standalone mode and a status bar style', () => {
    expect(html).toMatch(/name="viewport"[^>]*viewport-fit=cover/);
    expect(html).toMatch(/name="apple-mobile-web-app-capable" content="yes"/);
    expect(html).toMatch(/name="apple-mobile-web-app-status-bar-style"/);
  });
  it('references no absolute http URL for its own assets', () => {
    expect(html).not.toMatch(/(?:src|href)="http:\/\//);
  });
});

describe('built assets (when a build is present)', () => {
  const dist = new URL('../../../dist/', import.meta.url);
  const idx = new URL('index.html', dist);
  it.skipIf(!existsSync(idx))('index.html references only same-origin, root-relative assets', () => {
    const html = readFileSync(idx, 'utf8');
    const refs = [...html.matchAll(/(?:src|href)="([^"]+\.(?:js|css))"/g)].map((m) => m[1]);
    expect(refs.length).toBeGreaterThan(0);
    for (const r of refs) expect(r.startsWith('/') && !r.startsWith('//')).toBe(true);
  });
});
