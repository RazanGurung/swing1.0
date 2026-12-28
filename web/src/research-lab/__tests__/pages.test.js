import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { PAGES } from '../pages.js';
import { NAV, FLAT, API } from '../nav.js';
import { stageStates, whyWaiting, pipeline } from '../hypengine.js';
import { systemNodes } from '../command.js';
import { buildTimeline } from '../pages-learning.js';
import { tradeStats, inRange } from '../pages-paper.js';

const here = dirname(fileURLToPath(import.meta.url));
const fx = (n) => JSON.parse(readFileSync(resolve(here, 'fixtures', n), 'utf8'));
const NOW = Date.parse('2026-12-25T18:10:00Z');
const base = () => ({
  api: {
    portfolios: fx('api-portfolios.json'), central: fx('api-central.json'), hyp: fx('api-hypothesis-engine.json'), learning: fx('api-learning.json'), ops: fx('api-ops.json'),
    summary: { state: 'ok', freshness: {}, data: fx('summary.json').data }, validation: { state: 'ok', freshness: {}, data: fx('validation.json').data },
    improvement: { state: 'ok', freshness: {}, data: fx('improvement.json').data }, models: { state: 'ok', items: fx('models.json').items },
    hypotheses: { items: [{ id: 'H-000001', title: 'High-volume price expansion', created_at: '2026-12-24T07:07:59Z', originating_model: 'qwen3.5:4b' }] },
    status: { state: 'ok', service: 'online', published: { stage: 'idle' }, counts: { hypotheses_registered: 12, hypotheses_supported: 0, hypotheses_rejected: 0, experiments_completed: 3, experiments_pending: 0, experiments_running: 0 }, freshness: {} },
  },
  now: NOW, ui: { range: { preset: 'all', from: '', to: '' }, historyFilter: '', collapsed: {} },
});
const render = (id, ctx = base()) => PAGES[id].render(ctx);

describe('navigation', () => {
  it('groups the lab into the requested sections without duplicates', () => {
    expect(NAV.map((g) => g.group)).toEqual(['Overview', 'Research', 'Analytical Models', 'Central Intelligence', 'Paper Trading', 'Performance & Learning', 'Model Rehabilitation', 'Dynamic Model Weighting', 'Risk & Capital Intelligence', 'Entry & Exit Intelligence', 'Market Regime Intelligence', 'Central Decision Fusion', 'Leverage & Margin Intelligence', 'Decision Evaluation', 'Historical Replay & Learning', 'Autonomous Evolution & Promotion', 'Trade Economics Intelligence', 'Validation & Infrastructure']);
    const keys = FLAT.map((i) => i.key);
    expect(new Set(keys).size).toBe(keys.length);
    for (const label of ['Research Command Center', 'Hypothesis Engine', 'Knowledge Registry', 'Model Registry', 'Intelligence Overview', 'Decision History', 'Model Contributions', 'Knowledge Integration',
      'Portfolio Overview', 'Open Positions', 'Trade History', 'Risk and Leverage', 'Trade Postmortems', 'Intelligence Performance', 'ML Improvement', 'Analytical Improvement', 'Hypothesis Improvement',
      'Model Comparison', 'Learning History', 'Mistake Analysis', 'Independent Verification', 'Data Coverage', 'LLM Evaluations']) expect(FLAT.map((i) => i.label)).toContain(label);
  });
  it('every data key a page needs has an endpoint, and every nav id is routable', () => {
    for (const [id, p] of Object.entries(PAGES)) for (const k of p.needs) expect(API[k], `${id} needs ${k}`).toBeTruthy();
    const legacy = ['activity', 'hypotheses', 'experiments', 'findings', 'analytical', 'mlengine', 'intelligence', 'mllearning', 'analearn', 'performance', 'models'];
    for (const it of FLAT) expect(PAGES[it.id] || legacy.includes(it.id), it.id).toBeTruthy();
  });
});

describe('every page renders from real published data without throwing or leaking undefined', () => {
  for (const id of Object.keys(PAGES)) {
    it(id, () => {
      const html = render(id);
      expect(html.length).toBeGreaterThan(50);
      expect(html).not.toContain('undefined');
      expect(html).not.toContain('NaN');
      expect(html).not.toContain('[object Object]');
    });
  }
  it('survives completely missing data with an explicit state rather than zeros', () => {
    for (const id of Object.keys(PAGES)) {
      const html = PAGES[id].render({ api: {}, now: NOW, ui: base().ui });
      expect(html, id).not.toContain('undefined');
      expect(html, id).not.toContain('NaN');
    }
  });
  it('treats a 404 from an older backend as unavailable, never as empty or zero', () => {
    const c = base();
    c.api.ops = { __error: 'This endpoint is not available on the running server build yet.', state: 'unavailable', data: {} };
    for (const id of ['coverage', 'workers', 'verify']) expect(render(id, c)).toContain('not available on the running server build');
    expect(render('command', c)).toContain('Unavailable');
  });
});

describe('command center', () => {
  const html = render('command');
  it('shows real values and derives node status from data', () => {
    expect(html).toContain('Research Command Center'.slice(0, 0) + 'Central equity');
    expect(html).toContain('$10,000.00');
    const nodes = systemNodes(base());
    expect(nodes.map((n) => n.id)).toEqual(['market', 'models', 'validation', 'knowledge', 'central', 'risk', 'paper', 'perf', 'learn', 'engine']);
    expect(nodes.find((n) => n.id === 'engine').status).toBe('planned');
    expect(nodes.find((n) => n.id === 'paper').facts.join(' ')).toContain('simulation only');
  });
  it('does not claim healthy data collection when the heartbeat is old or missing', () => {
    const c = base();
    c.api.ops.data.market_archive.heartbeat.age_seconds = 4000;
    expect(systemNodes(c).find((n) => n.id === 'market').status).toBe('stale');
    delete c.api.ops;
    expect(systemNodes(c).find((n) => n.id === 'market').status).toBe('unavailable');
  });
  it('states the research-only limits', () => {
    expect(html).toContain('No live trading exists');
    expect(html).toContain('Planned');
  });
});

describe('Central Intelligence', () => {
  it('overview shows decisions, agreement and abstention logic from recorded probabilities', () => {
    const html = render('central');
    expect(html).toContain('Current decisions');
    expect(html).toContain('Both families lean down');
    expect(html).toContain('Selection for research is not authorization for live trading');
    expect(html).toContain('Connected inputs');
  });
  it('contributions list all six inputs with recorded weights and label derived values', () => {
    const html = render('central_contrib');
    for (const n of ['Price ML', 'Activity ML', 'Combined ML', 'Market Structure', 'Support &amp; Resistance', 'Volume Reference']) expect(html).toContain(n);
    expect(html).toContain('16.67');
    expect(html).toContain('derived from recorded values');
    expect(html).toContain('Insufficient evidence'); // no scored outcomes yet: reliability is not invented
  });
  it('knowledge pages state the veto-only authority and the 24-pair gate from published values', () => {
    const k = render('knowledge_integration');
    expect(k).toContain('May veto');
    expect(k).toContain('Cannot');
    const reg = render('knowledge');
    expect(reg).toContain('No knowledge has been registered');
    expect(reg).toMatch(/Required paired comparisons<\/div><div class="rl-metric-value">24</);
  });
  it('lists knowledge rules with progress against the required pairs', () => {
    const c = base();
    c.api.central.data.knowledge.rules = [{ test: 'B-0003', state: 'shadow', shadow: 6, needed: 24, shadow_gain_usd: 1.25, feedback: 0, feedback_usd: 0, reason: 'Awaiting paired outcomes' }];
    const html = render('knowledge', c);
    expect(html).toContain('B-0003');
    expect(html).toContain('6 / 24');
  });
});

describe('paper trading', () => {
  it('keeps portfolios separate, labels derived figures, and never presents a summed account', () => {
    const html = render('pt_overview');
    expect(html).toContain('Central Intelligence portfolio (primary)');
    expect(html).toContain('never summed');
    for (const n of ['Price ML', 'Activity ML', 'Combined ML', 'Frequency benchmark']) expect(html).toContain(n);
    expect(html).toContain('Derived from closed trades');
    expect(html).toContain('Simulation only');
    expect(html).not.toMatch(/Total (equity|balance) across/i);
  });
  it('does not fabricate equity curves, direction splits or itemized fees', () => {
    const html = render('pt_overview');
    expect(html).toContain('not the account equity curve');
    expect(html).toContain('not available');
    expect(html).toContain('not itemized');
  });
  it('time filters narrow the closed-trade set', () => {
    const closed = fx('api-portfolios.json').data.closed_trades;
    expect(tradeStats(closed).n).toBe(closed.length);
    const none = { range: { preset: 'custom', from: '2030-01-01', to: '2030-01-02' } };
    expect(closed.filter((t) => inRange(t.target_utc, none, NOW)).length).toBe(0);
    expect(closed.filter((t) => inRange(t.target_utc, { range: { preset: 'all' } }, NOW)).length).toBe(closed.length);
    expect(inRange('2026-12-25 08:00:00', { range: { preset: '1d' } }, NOW)).toBe(true);
    expect(inRange('2026-12-20 08:00:00', { range: { preset: '1d' } }, NOW)).toBe(false);
  });
  it('open positions join the margin monitor and derive liquidation distance', () => {
    const html = render('pt_positions');
    expect(html).toContain('Liquidation px');
    expect(html).toContain('Distance to liq.');
    expect(html).toContain('Central Intelligence has no open position');
    expect(html).toContain('risk stop');
  });
  it('trade history says exactly which per-trade fields are not published', () => {
    const html = render('pt_trades');
    expect(html).toContain('are not published per trade');
    expect(html).toContain('Abstentions');
  });
  it('risk page explains leverage selection and shows the counterfactual as awaiting data', () => {
    const html = render('pt_risk');
    expect(html).toContain('20×');
    expect(html).toContain('Cold start');
    expect(html).toContain('Awaiting the first completed comparison');
    expect(html).toContain('hindsight-best result, which was never known at entry');
  });
  it('postmortems are an honest empty state', () => {
    expect(render('pt_post')).toContain('Awaiting trade postmortem engine');
  });
  it('never offers any order control', () => {
    for (const id of ['pt_overview', 'pt_positions', 'pt_trades', 'pt_risk', 'central']) {
      const html = render(id);
      expect(html).not.toMatch(/<button[^>]*>\s*(buy|sell|place|close position|cancel order)/i);
      expect(html).not.toMatch(/data-action=/);
    }
  });
});

describe('hypothesis pipeline', () => {
  const items = fx('api-hypothesis-engine.json').data.progress.items;
  it('derives stage states only from published fields', () => {
    const s = stageStates({ created_at: '2026-12-25T00:00:00Z' }, items['H-000003']);
    expect(s.generated.state).toBe('done');
    expect(s.corrected.state).toBe('done'); // H-000003 was corrected
    expect(s.historical.state).toBe('done');
    expect(s.forward.state).toBe('active');
    expect(s.evaluation.state).toBe('notreached');
    expect(s.shadow.state).toBe('notreached'); // never implied
    expect(stageStates({}, items['H-000005']).corrected.state).toBe('na');
  });
  it('Track A pilot hypotheses never claim independent stages', () => {
    const s = stageStates({}, items['H-000002']);
    expect(s.method.state).toBe('na');
    expect(s.forward.state).toBe('notreached');
    expect(whyWaiting({}, items['H-000002'])).toContain('Track A');
  });
  it('explains why a hypothesis is waiting with real counts and shared tests, without dates', () => {
    const why = whyWaiting({}, items['H-000005']);
    expect(why).toContain('Shared test already in progress with H-000006');
    expect(why).toContain('0 of 20');
    expect(why).toContain('0 of 80');
    expect(whyWaiting({}, null)).toContain('No independent study record');
    expect(pipeline({}, items['H-000005'])).not.toMatch(/ETA|expected completion|\d+ days/i);
  });
  it('unknown without a study record', () => {
    expect(stageStates({}, undefined).forward.state).toBe('unknown');
  });
});

describe('learning pages', () => {
  it('learning history contains only recorded events, newest first, each linked to a page', () => {
    const ev = buildTimeline(base());
    expect(ev.length).toBeGreaterThan(10);
    for (let i = 1; i < ev.length; i += 1) expect(Date.parse(ev[i - 1].at)).toBeGreaterThanOrEqual(Date.parse(ev[i].at));
    const types = new Set(ev.map((e) => e.type));
    for (const t of ['weight_changed', 'model_fitted', 'trade_closed', 'hypothesis_generated']) expect(types.has(t)).toBe(true);
    expect(types.has('prediction_scored')).toBe(false); // nothing has matured: nothing is invented
    expect(ev.every((e) => Array.isArray(e.go))).toBe(true);
  });
  it('history page filters by type', () => {
    const c = base();
    c.ui.historyFilter = 'trade_closed';
    const html = render('history', c);
    expect(html).toContain('Trade closed');
    expect(html).not.toContain('Weight changed</span><span class="rl-event-comp"');
  });
  it('mistake analysis uses real repeat counts and marks development stages as awaiting the engine', () => {
    const html = render('mistakes');
    expect(html).toContain('Repeated direction errors');
    expect(html).toContain('Awaiting model improvement engine');
    expect(html).toContain('no challenger versions, causes or corrections are invented');
  });
  it('model comparison separates targets', () => {
    const html = render('compare');
    expect(html).toContain('probability of a positive eight-hour return');
    expect(html).toContain('Trend-state transition (a different target)');
    expect(html).toContain('carries no bullish or bearish direction');
  });
  it('hypothesis improvement keeps historical results exploratory and shows real progress', () => {
    const html = render('hyp_improve');
    expect(html).toContain('exploratory');
    expect(html).toContain('B-0001');
    expect(html).toContain('0 / 20');
    expect(html).toContain('Improvement here means the research process getting stricter');
  });
});

describe('infrastructure', () => {
  it('coverage distinguishes before-start, missing and observed hours', () => {
    const html = render('coverage');
    expect(html).toContain('rl-hm-before');
    expect(html).toContain('rl-hm-ok');
    expect(html).toContain('cannot prove completeness');
    expect(html).toContain('Source inventory');
  });
  it('workers never call a worker healthy from configuration alone', () => {
    const c = base();
    c.api.ops.data.workers.items[0] = { ...c.api.ops.data.workers.items[0], name: '<img src=x onerror=alert(1)>', state: 'stale' };
    const html = render('workers', c);
    expect(html).not.toContain('<img');
    expect(html).toContain('Collectors'.slice(0, 0) + 'Delayed or stale');
    expect(html).toContain('Runtime, CPU and memory per run are not recorded');
  });
  it('verification keeps Track A, autonomy evidence and the sealed holdout separate', () => {
    const html = render('verify');
    expect(html).toContain('Track A');
    expect(html).toContain('Performance is sealed');
    expect(html).toContain('Is JEV improving on its own');
    expect(html).toContain('Awaiting model improvement engine');
    expect(html).toContain('Nothing on this dashboard writes to or changes the verification process');
    const c = base();
    c.api.ops.data.track_a.compromised = true;
    expect(render('verify', c)).toContain('COMPROMISED');
  });
});
