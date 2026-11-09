import { describe, expect, it } from 'vitest';
import { classifyOpportunity, compareScannerOpportunities, computeScannerRankingQuality,
  ARCHETYPES } from '../scanner-service.js';

const ready = { status: 'ready', isProvisional: false, requiredInputs: 5,
  availableInputs: 5, missingInputs: [] };
const base = { coin: 'BTC', currentPx: 100, score: 60, dayNtlVlm: 80e6,
  archetype: ARCHETYPES.BREAKOUT_LONG, setupDirection: 'long',
  setupEvidence: { kind: 'candle-levels', confirmation: 'candidate', hasConflict: false, conflicts: [] },
  dataReadiness: ready };
const partial = { ...ready, status: 'provisional', isProvisional: true, availableInputs: 4,
  missingInputs: ['fresh CVD'] };
const quality = extra => computeScannerRankingQuality({ ...base, ...extra });

describe('scanner evidence priority', () => {
  it('puts complete coherent candidates ahead of higher-intensity incomplete and conflicting rows', () => {
    const complete = { ...base, coin: 'COMPLETE', score: 60 };
    const incomplete = { ...base, coin: 'PARTIAL', score: 100, dataReadiness: partial };
    const mixed = { ...base, coin: 'MIXED', score: 100,
      setupEvidence: { ...base.setupEvidence, hasConflict: true, conflicts: ['opposing whale flow'] } };
    expect([mixed, incomplete, complete].sort(compareScannerOpportunities).map(row => row.coin))
      .toEqual(['COMPLETE', 'MIXED', 'PARTIAL']);
    expect(complete.score).toBe(60);
    expect(incomplete.score).toBe(100);
  });

  it('retains intensity, daily liquidity and ticker tie-breaks inside a priority group', () => {
    const rows = [
      { ...base, coin: 'Z', score: 70 },
      { ...base, coin: 'LOW', score: 60, dayNtlVlm: 1e9 },
      { ...base, coin: 'A', score: 70 },
      { ...base, coin: 'LIQUID', score: 70, dayNtlVlm: 1e9 },
    ];
    expect(rows.sort(compareScannerOpportunities).map(row => row.coin)).toEqual(['LIQUID', 'A', 'Z', 'LOW']);
  });

  it('keeps halted rows below every non-halted category', () => {
    const halted = { ...base, score: 100, isToxicHalted: true };
    const watch = { ...base, score: 1, dataReadiness: partial, setupDirection: 'neutral' };
    expect(compareScannerOpportunities(halted, watch)).toBeGreaterThan(0);
    expect(quality({ isToxicHalted: true })).toMatchObject({ priority: 0, status: 'halted' });
  });

  it('requires all five live core groups; four-group direct classifier coverage is incomplete', () => {
    expect(quality({})).toMatchObject({ priority: 4, status: 'candidate' });
    expect(quality({ dataReadiness: { ...ready, requiredInputs: 4, availableInputs: 4 } }))
      .toMatchObject({ priority: 2, status: 'provisional' });
    for (const dataReadiness of [null, undefined, partial, { ...ready, missingInputs: ['CVD'] },
      { ...ready, isProvisional: true }, { ...ready, status: 'provisional' }]) {
      expect(quality({ dataReadiness }).priority).toBe(2);
    }
  });

  it('treats a measured zero CVD and no optional events as valid complete inputs', () => {
    const output = classifyOpportunity({ coin: 'BTC', currentPx: 101, change24h: 4,
      oi: 80e6, dayNtlVlm: 90e6, ath: 500, atl: 10, cvdValue: 0, candleContextReady: true,
      activeIndicators: { vwap7d: 100, vwap30d: 100, vwap90d: 100 },
      monthlyVp: { pocPrice: 100, vahPrice: 105, valPrice: 95 }, now: 1_800_000_000_000 });
    expect(output.dataReadiness).toEqual(ready);
    expect(computeScannerRankingQuality(output)).toMatchObject({ priority: 4, status: 'candidate' });
    expect(output.whaleScore).toBe(0);
    expect(output.liqScore).toBe(0);
    expect(output.newsScore).toBe(0);
  });

  it('uses watch priority for funding-only squeeze risk and resting-pool estimates', () => {
    expect(quality({ archetype: ARCHETYPES.SHORT_SQUEEZE,
      setupEvidence: { kind: 'funding-pressure' } })).toMatchObject({ priority: 3, status: 'watch' });
    expect(quality({ archetype: ARCHETYPES.LIQ_MAGNET })).toMatchObject({ priority: 3, status: 'watch' });
    expect(quality({ archetype: ARCHETYPES.SHORT_SQUEEZE,
      setupEvidence: { kind: 'executed-liquidation' } })).toMatchObject({ priority: 4, status: 'candidate' });
  });

  it('cannot improve priority by adding a conflict, removing core coverage, or halting', () => {
    for (const setupDirection of ['long', 'short', 'neutral']) {
      for (const dataReadiness of [ready, partial]) {
        const original = { ...base, setupDirection, dataReadiness };
        const priority = computeScannerRankingQuality(original).priority;
        expect(computeScannerRankingQuality({ ...original,
          setupEvidence: { ...original.setupEvidence, conflicts: ['opposing CVD oscillator'] } }).priority)
          .toBeLessThanOrEqual(priority);
        expect(computeScannerRankingQuality({ ...original, dataReadiness: partial }).priority)
          .toBeLessThanOrEqual(priority);
        expect(computeScannerRankingQuality({ ...original, isToxicHalted: true }).priority).toBe(0);
      }
    }
  });

  it('does not promote contradictory metadata or invalid prices', () => {
    for (const setupEvidence of [{ hasConflict: true }, { confirmation: 'contested' },
      { presentation: 'watch' }, { conflicts: ['opposing Jev pressure'], hasConflict: false }]) {
      expect(quality({ setupEvidence }).status).toBe('watch');
    }
    for (const currentPx of [0, -1, NaN, Infinity]) expect(quality({ currentPx }).status).toBe('watch');
    expect(quality({ archetype: ARCHETYPES.WATCH }).status).toBe('watch');
  });

  it('has deterministic ordering independent of input insertion order', () => {
    const rows = Array.from({ length: 50 }, (_, i) => ({ ...base, coin: `C${i}`, score: i % 7,
      dataReadiness: i % 2 ? ready : partial,
      setupEvidence: { ...base.setupEvidence, hasConflict: i % 3 === 0 },
      isToxicHalted: i % 11 === 0 }));
    const expected = [...rows].sort(compareScannerOpportunities).map(row => row.coin);
    expect([...rows].reverse().sort(compareScannerOpportunities).map(row => row.coin)).toEqual(expected);
    for (const a of rows) {
      expect(compareScannerOpportunities(a, a)).toBe(0);
      for (const b of rows) expect(Math.sign(compareScannerOpportunities(a, b)))
        .toBe(-Math.sign(compareScannerOpportunities(b, a)) || 0);
    }
  });

  it('preserves evidence priority invariants in 1000 seeded actual classifier scenarios', () => {
    let seed = 20261008;
    const random = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 2 ** 32; };
    for (let i = 0; i < 1000; i++) {
      const px = 10 ** (random() * 5);
      const output = classifyOpportunity({ coin: `SIM${i}`, currentPx: px, markPx: px,
        change24h: (random() - 0.5) * 60, dayNtlVlm: 10 ** (7 + random() * 3),
        oi: 10 ** (7 + random() * 3), funding: (random() - 0.5) * 0.1,
        ath: px * 3, atl: px * 0.1, cvdValue: random() < 0.2 ? null : random() * 2 - 1,
        candleContextReady: random() > 0.2,
        activeIndicators: random() < 0.2 ? null : { vwap7d: px * 1.01, vwap30d: px * 0.99, vwap90d: px },
        monthlyVp: { pocPrice: px, vahPrice: px * 1.02, valPrice: px * 0.98 },
        whaleFlowEntry: { buyVol: random() * 5e6, sellVol: random() * 5e6 },
        now: 1_800_000_000_000 });
      const before = JSON.stringify(output);
      const current = computeScannerRankingQuality(output);
      const addedConflict = computeScannerRankingQuality({ ...output,
        setupEvidence: { ...output.setupEvidence, conflicts: ['opposing whale flow'] } });
      const missingCore = computeScannerRankingQuality({ ...output, dataReadiness: partial });
      expect(addedConflict.priority, `seed=20261008 case=${i}`).toBeLessThanOrEqual(current.priority);
      expect(missingCore.priority, `seed=20261008 case=${i}`).toBeLessThanOrEqual(current.priority);
      expect(JSON.stringify(output)).toBe(before);
      expect(output.score).toBeGreaterThanOrEqual(0);
      expect(output.score).toBeLessThanOrEqual(100);
    }
  });
});
