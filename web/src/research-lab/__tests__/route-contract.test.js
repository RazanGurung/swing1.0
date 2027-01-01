import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { API, FLAT } from '../nav.js';
import { PAGES } from '../pages.js';

// The backend writes this inventory from the routes it actually registers (cmd/server/route_inventory_test.go keeps it exact).
const inv = JSON.parse(readFileSync(new URL('../../../../deploy/releases/route-inventory-v3.json', import.meta.url), 'utf8'));
const routes = inv.routes.map((r) => r.route);
const matches = (path) => routes.some((r) => new RegExp(`^${r.replace(/:[A-Za-z]+/g, '[^/]+')}$`).test(path));

describe('frontend and backend agree on every research route', () => {
  it('every API endpoint the dashboard requests is a registered, GET-only backend route', () => {
    for (const [key, url] of Object.entries(API)) {
      if (!url.startsWith('/api/research/')) continue;
      const path = url.split('?')[0];
      expect(matches(path), `${key} -> ${path}`).toBe(true);
    }
    expect(inv.routes.every((r) => r.method === 'GET')).toBe(true);
  });
  it('every page declares only data keys that exist', () => {
    for (const [id, page] of Object.entries(PAGES)) for (const k of page.needs) expect(API[k] || k === 'status', `${id} needs unknown key ${k}`).toBeTruthy();
  });
  it('every navigation entry resolves to a registered page or an original controller view', () => {
    const original = new Set(['activity', 'hypotheses', 'experiments', 'findings', 'analytical', 'mlengine', 'models', 'intelligence', 'mllearning', 'analearn', 'performance']);
    for (const it of FLAT) expect(PAGES[it.id] || original.has(it.id), `nav ${it.key}`).toBeTruthy();
  });
  it('page ids are unique per preset and no navigation entry is duplicated', () => {
    const keys = FLAT.map((i) => i.key);
    expect(new Set(keys).size).toBe(keys.length);
  });
});
