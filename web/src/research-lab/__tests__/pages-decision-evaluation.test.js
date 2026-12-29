import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';
import { EVALUATION_BANNER } from '../pages-decision-evaluation.js';

// Snapshots produced by the real decision evaluation engine from SYNTHETIC data (never production data); regenerate with decision-evaluation/tests/make_frontend_fixtures.py.
const dir = new URL('./fixtures/decision-evaluation/', import.meta.url);
const snap = (n) => JSON.parse(readFileSync(new URL(`${n}.json`, dir), 'utf8'));
const env = (n) => ({ state: 'ok', freshness: { stale: false }, data: snap(n).data });
const details = readdirSync(new URL('detail/', dir)).map((f) => f.replace('.json', ''));
const detailOf = (id) => ({ state: 'ok', freshness: { stale: false }, data: JSON.parse(readFileSync(new URL(`detail/${id}.json`, dir), 'utf8')).data });
const api = (review) => ({
  deSummary: env('summary'), deDecisions: env('decisions'), deAbstentions: env('abstentions'), deThresholds: env('thresholds'), dePatterns: env('patterns'), deQuestions: env('questions'),
  deEvolution: env('evolution'), deVerification: env('verification'), deHealth: env('health'), deLineage: env('lineage'), ...(review ? { deDetail: detailOf(review) } : {}),
});
const ctx = (over = {}, ui = {}, review) => ({ api: { ...api(review), ...over }, now: Date.now(), ui });
const IDS = ['de_overview', 'de_abstention', 'de_learning', 'de_verify'];
const abstained = snap('decisions').data.items.find((r) => r.action === 'NO_TRADE' && details.includes(r.review_id));

describe('decision evaluation pages', () => {
  it('are routable, grouped in one compact group, and every data key has a decision-evaluation endpoint', () => {
    expect(NAV.flatMap((g) => g.items).filter((i) => i.heading === 'Decision Evaluation')).toHaveLength(1);
    for (const id of IDS) {
      expect(PAGES[id], id).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/decision-evaluation\//);
    }
  });
  it('render the engine’s real snapshot shape without placeholder text', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx({}, {}, abstained.review_id));
      expect(html.length, id).toBeGreaterThan(300);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
    }
  });
  it('states the read-only banner on every page, including a gated one', () => {
    for (const id of IDS) {
      expect(PAGES[id].render(ctx()), id).toContain(EVALUATION_BANNER);
      const gated = PAGES[id].render(ctx(Object.fromEntries(PAGES[id].needs.map((k) => [k, { state: 'unavailable', message: 'x', data: {} }]))));
      expect(gated, `${id} gated`).toContain(EVALUATION_BANNER);
    }
    expect(EVALUATION_BANNER).toContain('MAXIMUM LEVERAGE 20×');
  });
  it('has no control that could trade or change anything', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx({}, {}, abstained.review_id));
      expect(html, id).not.toMatch(/<form|<input|<select|<textarea/i);
      expect(html, id).not.toMatch(/\b(place order|close position|deposit|withdraw|execute|promote|approve)\b|>\s*(buy|sell)\s*</i);
    }
  });
  it('shows the two independent dimensions as an interactive matrix whose counts match the summary', () => {
    const html = PAGES.de_overview.render(ctx());
    const m = snap('summary').data.outcome_matrix;
    for (const [cell, n] of Object.entries(m)) expect(html).toContain(`data-rl-dematrix="${cell}"`) && expect(n).toBeGreaterThan(0);
    const picked = Object.keys(m)[0];
    const [f, q] = picked.split('|');
    const filtered = PAGES.de_overview.render(ctx({}, { deCell: picked }));
    const rows = (filtered.match(/data-rl-dereview=/g) || []).length;
    expect(rows).toBe(snap('decisions').data.items.filter((r) => r.financial_outcome === f && r.quality === q).length);
    expect(rows).toBeLessThanOrEqual(m[picked]);
  });
  it('drills down to why a rejection happened, what it was compared with and what could not be established', () => {
    const html = PAGES.de_overview.render(ctx({}, { deReview: abstained.review_id }, abstained.review_id));
    expect(html).toContain('Why it did not trade');
    expect(html).toContain('First stop');
    expect(html).toContain('Alternatives used');
    expect(html).toContain('Reused from the leverage engine');
    expect(html).toMatch(/hindsight only/i);
    expect(html).toContain('When each thing was known');
  });
  it('never presents a descriptive figure as an improvement', () => {
    const v = PAGES.de_verify.render(ctx());
    expect(v).toContain('Is JEV improving itself?');
    expect(v).toMatch(/insufficient evidence/i);
    const a = PAGES.de_abstention.render(ctx());
    expect(a).toContain('Hindsight only');
    expect(a).toMatch(/not an improvement|preliminary observation/);
    expect(a).not.toMatch(/\b(validated improvement|proven)\b/i);
  });
  it('keeps provenance of every change separate and never claims a human or deployment change as autonomous', () => {
    const html = PAGES.de_verify.render(ctx());
    expect(html).toContain('Who made each change');
    expect(html).toMatch(/never claimed as autonomous/);
  });
  it('shows absence as absence, not zero', () => {
    const empty = PAGES.de_learning.render(ctx({ dePatterns: { state: 'ok', freshness: { stale: false }, data: { items: [] } }, deQuestions: { state: 'ok', freshness: { stale: false }, data: { items: [] } }, deEvolution: { state: 'ok', freshness: { stale: false }, data: { stages: [] } } }));
    expect(empty).toContain('No pattern has recurred often enough');
    expect(empty).toContain('Not published yet');
    const nodata = PAGES.de_overview.render(ctx({ deSummary: { state: 'ok', freshness: { stale: false }, data: { total_decisions: 0, coverage: [], outcome_matrix: {} } }, deDecisions: { state: 'unavailable', data: {} } }));
    expect(nodata).toContain('nothing can be evaluated and nothing is wrong');
  });
  it('escapes everything it renders', () => {
    const evil = { state: 'ok', freshness: { stale: false }, data: { ...snap('abstentions').data, rejection_reasons: [{ reason: '<img src=x onerror=alert(1)>', n: 3 }] } };
    const html = PAGES.de_abstention.render(ctx({ deAbstentions: evil }));
    expect(html).not.toContain('<img src=x');
  });
  it('shows the correction lifecycle with explicit and inferred links kept apart, and never presents a waiting proposal as accepted', () => {
    const lin = snap('lineage').data;
    expect(lin.items.length).toBeGreaterThan(0);
    const first = lin.items[0].proposal_id;
    const html = PAGES.de_learning.render(ctx({}, { deProposal: first }));
    expect(html).toContain('Correction lifecycle');
    expect(html).toContain(first);
    expect(html).toMatch(/proposal only/i);
    expect(html).toMatch(/explicit/i);
    expect(html).not.toMatch(/promoted isolated|independently validated not promoted/i);
    expect(html).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
    expect(html).toContain('competing explanations');
  });
  it('degrades honestly when the lineage document is not published (older engine)', () => {
    const html = PAGES.de_learning.render(ctx({ deLineage: { state: 'unavailable', message: 'x', data: {} } }));
    expect(html).toContain('Correction lifecycle');
    expect(html).toContain('Lineage publication not available yet');
    expect(html).toMatch(/Compatible publisher upgrade pending/);
  });
});
