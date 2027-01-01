import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { NAV, FLAT, API } from '../nav.js';
import { cbLearning, cbReasoning, cbAgents, modePill } from '../pages-central-brain.js';

// Fixtures are produced by the real Fusion publisher from fake providers and a synthetic test world (see each file's _fixture field).
const fixture = (n) => JSON.parse(readFileSync(new URL(`./fixtures/brain/${n}.json`, import.meta.url), 'utf8')).data;
const ok = (data) => ({ state: 'ok', freshness: { stale: false, generated_at: '2027-01-15T08:00:00Z', age_seconds: 60 }, data });
// Labels are humanised to lower case by the UI kit, so wording is matched case-insensitively.
const seen = (html, text) => expect(html.toLowerCase()).toContain(text.toLowerCase());
const gone = { state: 'unavailable', message: 'not published', data: {} };

const SPECIALISTS = ok({
  note: 'forecast-level accounting for the directional specialists only',
  version_partition: 'by specialist name; the forecast model version is not recorded in Fusion\u2019s decision inputs',
  specialists: {
    price: { status: 'MEASURED', n: 84, brier: 0.2412, brier_skill_vs_coin: 0.0352, brier_minus_ensemble: -0.0031, hit_rate: 0.5714, decisive_correct: 6, decisive_wrong: 9,
      relation_to_fusion: { FOLLOWED: { n: 40, hit_rate: 0.6 }, OVERRULED: { n: 20, hit_rate: 0.45 } } },
    structure: { status: 'INSUFFICIENT', n: 7, min_n: 20 },
  },
});

describe('Central Brain pages are registered', () => {
  it('every new nav id has a renderer and every endpoint it needs is mapped', () => {
    for (const id of ['cb_learning', 'cb_reasoning', 'cb_agents']) {
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      expect(typeof PAGES[id].render).toBe('function');
      for (const k of PAGES[id].needs) expect(API[k]).toMatch(/^\/api\/research\/fusion\/brain/);
    }
    const inGroup = (g) => NAV.find((x) => x.group === g).items.map((i) => i.id);
    expect(inGroup('05 Central Brain')).toContain('cb_reasoning');
    expect(inGroup('09 Autonomous Learning')).toContain('cb_learning');
    expect(inGroup('04 Specialist Agents')).toContain('cb_agents');
  });
});

describe('Learning loop page', () => {
  const html = cbLearning({ api: { cbBrain: ok(fixture('brain')) } });
  it('shows what has been examined, labels a disabled layer as not enabled, and states unknown as unknown', () => {
    expect(html).toContain('Learning not enabled');
    expect(html).toContain('Decisions recorded');
    expect(html).toContain('Not measured');
    expect(html).toContain('skills adopted');
    expect(html).not.toMatch(/undefined|NaN|\[object/);
  });
  it('separates activity from improvement and refuses to report hindsight as achievable', () => {
    expect(html).toContain('only the last counts');
    expect(html).toContain('never computed or reported as achievable performance');
    seen(html, 'Insufficient evidence');
  });
  it('shows an accurate unavailable state when the publication is missing', () => {
    const out = cbLearning({ api: { cbBrain: gone } });
    expect(out).toContain('Central Brain learning');
    expect(out).not.toMatch(/undefined|NaN/);
  });
});

describe('Reasoning and deliberation page', () => {
  const html = cbReasoning({ api: { cbReasoning: ok(fixture('brain_reasoning')) } });
  it('reports the mode that actually ran for each deliberation', () => {
    seen(html, 'Two model deliberation');
    seen(html, 'Three model deliberation');
    expect(html).toContain('Models have run');
    expect(html).toContain('never set a trade, leverage, margin or threshold');
  });
  it('shows a model failure as a failure and usefulness as not published, never as a number', () => {
    seen(html, 'Timeout 2');
    expect(html).toContain('Not published');
    expect(html).toContain('Whether a model');
  });
  it('never shows model text and never yields undefined or NaN', () => {
    expect(html).not.toContain('synthetic e2');
    expect(html).not.toMatch(/undefined|NaN|\[object/);
  });
  it('with no deliberation it says the deterministic path stands alone', () => {
    const out = cbReasoning({ api: { cbReasoning: ok({ status: 'NO_DELIBERATIONS', has_run: false, deliberations_total: 0, deliberations: [], models: {}, current_mode: 'DETERMINISTIC_ONLY',
      current_mode_reason: 'no deliberation has been recorded', value: { by_mode: {}, value_available: false, note: 'value is UNAVAILABLE' }, advisory: { influences_decision: false, consensus_is_proof: false }, unknown: [] }) } });
    expect(out).toContain('No model has run');
    seen(out, 'Deterministic only');
    expect(out).toContain('deterministic path stands alone');
    expect(out).toContain('No comparison is possible yet');
  });
  it('escapes anything that arrives in a model identity', () => {
    const d = fixture('brain_reasoning');
    d.models = { 'x@abcdef0123': { model_id: '<img src=x onerror=alert(1)>', family: 'f', attempts: 1, failed: {} } };
    const out = cbReasoning({ api: { cbReasoning: ok(d) } });
    expect(out).not.toContain('<img src=x');
  });
  it('maps every derived mode to a pill', () => {
    for (const m of ['THREE_MODEL_DELIBERATION', 'TWO_MODEL_DELIBERATION', 'SINGLE_MODEL_REVIEW', 'DEFERRED_RESOURCE_LIMIT', 'UNAVAILABLE', 'DETERMINISTIC_ONLY']) expect(modePill(m)).toContain('rl-pill');
  });
});

describe('Specialist accountability page', () => {
  const html = cbAgents({ api: { cbSpecialists: SPECIALISTS } });
  it('scores a specialist with enough outcomes and refuses to rank one without', () => {
    expect(html).toContain('price');
    expect(html).toContain('0.241');
    expect(html).toContain('Not yet scored');
    expect(html).toContain('structure');
    expect(html).toContain('never ranked');
  });
  it('states that forecast quality is not trading value and shows how Fusion treated the specialist', () => {
    expect(html).toContain('not trading value');
    seen(html, 'Overruled');
    expect(html).not.toMatch(/undefined|NaN|\[object/);
  });
  it('handles an empty roster', () => {
    const out = cbAgents({ api: { cbSpecialists: ok({ specialists: {}, note: 'n', version_partition: 'v' }) } });
    expect(out).toContain('No specialist has enough settled outcomes');
  });
});
