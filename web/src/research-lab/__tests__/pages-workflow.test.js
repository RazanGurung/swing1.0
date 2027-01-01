// Prepared during the testing freeze; NOT yet executed. Run with the frontend suite in the later verification phase.
import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { wfWorkflow, wfApply } from '../pages-workflow.js';
import { deriveArchitecture, COMPONENTS, CONNECTIONS } from '../architecture.js';
import { NAV, FLAT } from '../nav.js';

const F = path.join(__dirname, 'fixtures');
const rd = (p) => { const f = path.join(F, p); if (!fs.existsSync(f)) return null; const j = JSON.parse(fs.readFileSync(f, 'utf8')); return { state: 'ok', data: j.data ?? j, freshness: { stale: false, generated_at: j.generated_at } }; };
const api = () => ({ fuStatus: rd('fusion/status.json'), fuOverview: rd('fusion/overview.json'), fuHealth: rd('fusion/health.json'), fuContrib: rd('fusion/contributions.json'), fuVerify: rd('fusion/verification.json'),
  fuDecisions: rd('fusion/decisions.json'), ecIntegration: rd('economics-live/integration.json'), summary: rd('summary.json') });

describe('architecture model', () => {
  it('uses only known components in every connection and keeps the four statuses independent', () => {
    const ids = new Set(COMPONENTS.map((c) => c.id));
    for (const c of CONNECTIONS) { expect(ids.has(c.from)).toBe(true); expect(ids.has(c.to)).toBe(true); }
    const a = deriveArchitecture(api());
    for (const c of a.components) for (const k of ['running', 'connected', 'contributing', 'improving']) expect(c[k].status).toBeTruthy();
  });
  it('confirms consumption only from Fusion per-decision usage rows', () => {
    const a = deriveArchitecture(api());
    const byId = Object.fromEntries(a.connections.map((c) => [c.id, c.conn]));
    expect(byId.c08.status).toBe('CONSUMPTION_CONFIRMED');
    expect(byId.c10.status).toBe('CONFIGURED'); // knowledge was read but failed open
    expect(byId.c16.status).toBe('DISCONNECTED'); // leverage exploration has no consumer in Fusion
    expect(byId.c13.status).toBe('SHADOW_ONLY');
    expect(byId.c12.status).toBe('DISCONNECTED'); // reasoning is advisory only
  });
  it('never reports improvement without an independent conclusion, and never reports zero for missing data', () => {
    const none = deriveArchitecture({});
    expect(none.components.every((c) => c.improving.status === 'NOT_EVALUATED')).toBe(true);
    expect(none.components.every((c) => c.running.status === 'UNKNOWN')).toBe(true);
    expect(none.connections.filter((c) => c.runtime?.usage).every((c) => c.conn.status !== 'CONSUMPTION_CONFIRMED')).toBe(true);
  });
  it('a stale publication is STALE, not healthy', () => {
    const a = api(); a.fuStatus = { ...a.fuStatus, freshness: { stale: true } };
    expect(deriveArchitecture(a).components.find((c) => c.id === 'fusion').running.status).toBe('STALE');
  });
});

describe('workflow page', () => {
  it('renders every view without unresolved tokens', () => {
    const a = api(); const id = a.fuDecisions.data.items.find((d) => d.role === 'PRIMARY')?.id;
    for (const wf of [{}, wfApply({}, 'view:intended'), wfApply({}, 'level:exec'), wfApply(wfApply({}, 'select:fusion'), 'focus:fusion'), wfApply({}, `decision:${id}`), wfApply({}, 'filter:disconnected')]) {
      const h = wfWorkflow({ api: a, ui: { wf } });
      expect(h).not.toMatch(/undefined|NaN|\[object/);
      expect(h).toContain('Live');
    }
  });
  it('does not animate and does not offer any action that writes', () => {
    const h = wfWorkflow({ api: api(), ui: {} });
    expect(h).not.toMatch(/<animate|animateMotion|stroke-dashoffset/);
    expect(h).not.toMatch(/method="post"|<form/i);
  });
  it('actual view hides connections that have no consumer; intended view shows them', () => {
    const act = wfWorkflow({ api: api(), ui: { wf: wfApply({}, 'view:actual') } });
    const int = wfWorkflow({ api: api(), ui: { wf: wfApply({}, 'view:intended') } });
    expect((int.match(/wf-l-missing/g) || []).length).toBeGreaterThan((act.match(/wf-l-missing/g) || []).length);
  });
  it('wfApply is pure and resets', () => {
    const s = wfApply({}, 'zoom:in');
    expect(s.zoom).toBe(1.25);
    expect(wfApply(s, 'reset').zoom).toBe(1);
  });
});

describe('navigation', () => {
  it('has twelve sections and lists every page exactly once', () => {
    expect(NAV).toHaveLength(12);
    const keys = FLAT.map((i) => i.key);
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys).toContain('wf_workflow');
  });
});
