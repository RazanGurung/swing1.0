import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { cleanLineage } from '../pages-decision-evaluation.js';

const dir = new URL('./fixtures/decision-evaluation/', import.meta.url);
const snap = (n) => JSON.parse(readFileSync(new URL(`${n}.json`, dir), 'utf8'));
const env = (n) => ({ state: 'ok', freshness: { stale: false }, data: snap(n).data });
const base = () => ({ dePatterns: env('patterns'), deQuestions: env('questions'), deEvolution: env('evolution') });
const render = (deLineage, ui = {}) => PAGES.de_learning.render({ api: { ...base(), deLineage }, now: Date.now(), ui });
const lin = () => snap('lineage').data;
const text = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

describe('Decision Evaluation lineage page', () => {
  it('real engine publication: renders the opportunity-to-outcome chain with recorded and missing stages', () => {
    const l = lin();
    const first = l.items[0];
    const t = text(render({ state: 'ok', freshness: { stale: false }, data: l }, { deProposal: first.proposal_id }));
    expect(t).toContain(`Chain for ${first.proposal_id}`);
    expect(t).toMatch(/Original opportunity/);
    expect(t).toMatch(/Rollback or subsequent correction/);
    expect(t).toMatch(/Recorded/);
    expect(t).toMatch(/Not recorded/);
    expect(t).toMatch(/nothing is inferred from timing or similarity/);
    expect(t).not.toMatch(/\[object Object\]|undefined|NaN/);
  });

  it('older engine without lineage.json: explicit upgrade-pending message and nothing substituted', () => {
    const t = text(render({ state: 'unavailable', message: 'not published', data: {} }));
    expect(t).toMatch(/Compatible publisher upgrade pending/);
    expect(t).toMatch(/promotion controller&#39;s own lineage is a different record/);
    expect(t).toMatch(/Patterns/); // the rest of the page still renders
  });

  it('invalid or degraded lineage is reported, not hidden and not trusted', () => {
    for (const state of ['invalid', 'degraded']) {
      const t = text(render({ state, message: 'The publication manifest is not valid JSON.', data: {} }));
      expect(t).toMatch(/could not be read/);
      expect(t).toMatch(/not valid JSON/);
    }
  });

  it('empty and malformed lineage do not break the page', () => {
    expect(text(render({ state: 'ok', freshness: { stale: false }, data: { ...lin(), items: [] } }))).toMatch(/No correction proposal has been published yet/);
    for (const data of [{ items: 'x' }, { items: null }, {}, { items: [null, 5, {}, { proposal_id: 7 }] }]) {
      const t = text(render({ state: 'ok', freshness: { stale: false }, data }));
      expect(t).not.toMatch(/\[object Object\]|NaN/);
      expect(t).toMatch(/Patterns/);
    }
  });

  it('a stale lineage publication is flagged by the page banner and still shown', () => {
    const t = text(render({ state: 'ok', freshness: { stale: true, age_seconds: 99999 }, data: lin() }));
    expect(t).toMatch(/Correction lifecycle/);
  });

  it('duplicate proposal identifiers keep the first record and are called out', () => {
    const l = lin();
    const dup = { ...l, items: [l.items[0], { ...l.items[0], state: 'PROMOTED' }, ...l.items.slice(1)] };
    const t = text(render({ state: 'ok', freshness: { stale: false }, data: dup }, { deProposal: l.items[0].proposal_id }));
    expect(t).toMatch(/1 repeated proposal identifier\(s\) in the publication were ignored/);
    expect(cleanLineage(dup.items).items.find((i) => i.proposal_id === l.items[0].proposal_id).state).toBe(l.items[0].state);
  });

  it('circular parent relationships are flagged and never followed', () => {
    const a = { proposal_id: 'A', parent_proposal_id: 'B', state: 'PROPOSED', chain: { stages: [] } };
    const b = { proposal_id: 'B', parent_proposal_id: 'A', state: 'PROPOSED', chain: { stages: [] } };
    const c = { proposal_id: 'C', parent_proposal_id: 'A', state: 'PROPOSED', chain: { stages: [] } };
    expect([...cleanLineage([a, b, c]).cyclic].sort()).toEqual(['A', 'B']);
    const t = text(render({ state: 'ok', freshness: { stale: false }, data: { ...lin(), items: [a, b, c] } }, { deProposal: 'A' }));
    expect(t).toMatch(/circular parent relationship/);
  });

  it('a partial lifecycle shows recorded stages and what the missing ones depend on', () => {
    const item = { proposal_id: 'P1', target_engine: 'fusion', state: 'REJECTED_WITH_REASON', standing: 'CLOSED_WITHOUT_IMPROVEMENT', changes: { min_edge: [0.02, 0.015] }, explicit_links: 1, inferred_links: 0, states: [], links: [],
      chain: { proposal_id: 'P1', basis: 'b', retry_count: 1, rejection_reason: 'would not alter any decision', last_successful_transition: { state: 'REJECTED_WITH_REASON', at_ms: 1798513124913 },
        stages: [{ stage: 'CORRECTION_PROPOSAL', status: 'RECORDED', evidence: [{ proposal_id: 'P1' }] }, { stage: 'CHALLENGER_EXPERIMENT', status: 'NOT_RECORDED', evidence: [], missing: 'no challenger carries this proposal identifier' }] } };
    const t = text(render({ state: 'ok', freshness: { stale: false }, data: { ...lin(), items: [item] } }, { deProposal: 'P1' }));
    expect(t).toMatch(/no challenger carries this proposal identifier/);
    expect(t).toMatch(/Rejection reason: would not alter any decision/);
    expect(t).toMatch(/Retries: 1/);
  });
});
