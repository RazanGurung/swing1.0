import { describe, it, expect } from 'vitest';
import { normalizeWhalePositionGrowth } from '../whale-position-growth.js';
import { classifyOpportunity, computeWhaleFlowScore, computeScannerRankingQuality } from '../scanner-service.js';
import { applyFlowSnapshot, isFlowSnapshotEligible } from '../../state/market-trades.js';

const now = 1791471600000;
const evidence = overrides => ({ version: 2, source: 'hyperliquid-clearinghouse', coin: 'BTC', status: 'ready',
  asOfMs: now, oldestObservationMs: now - 120000, verifiedThroughMs: now - 1000,
  sampledWallets: 2, verifiedWallets: 2, longAddingWallets: 2, shortAddingWallets: 0,
  longAddedUsd: 250000, shortAddedUsd: 0, longReducedUsd: 0, shortReducedUsd: 0, longNetUsd: (overrides?.longAddedUsd ?? 250000) - (overrides?.longReducedUsd ?? 0),
  shortNetUsd: (overrides?.shortAddedUsd ?? 0) - (overrides?.shortReducedUsd ?? 0), ...overrides });
const base = { coin: 'BTC', currentPx: 100, markPx: 100, change24h: 0, oi: 100e6,
  dayNtlVlm: 200e6, funding: 0, cvdOscillatorValue: 0.8, now,
  activeIndicators: { vwap30d: 100, vwap7d: 100, vwap90d: 100, vwap365d: 100 },
  ath: 120, atl: 50 };

describe('verified sampled whale position growth', () => {
  it('keeps position evidence distinct from unchanged public-flow scoring', () => {
    const plain = computeWhaleFlowScore({ now, whaleFlowEntry: { buyVol: 4e6, sellVol: 1e6 } });
    const withPositions = computeWhaleFlowScore({ now, whaleFlowEntry: { buyVol: 4e6, sellVol: 1e6, positionGrowth: evidence() } });
    expect(withPositions.score).toBe(plain.score);
    expect(withPositions.positionGrowth).toMatchObject({ isEligible: true, direction: 'long', longAddedUsd: 250000 });
    expect(plain.positionGrowth).toBeUndefined();
  });

  it('derives direction from verified additions rather than trusting a direction string', () => {
    const raw = evidence({ longAddedUsd: 0, shortAddedUsd: 200000, longAddingWallets: 0, shortAddingWallets: 1, direction: 'long' });
    expect(normalizeWhalePositionGrowth(raw, now).direction).toBe('short');
    expect(normalizeWhalePositionGrowth(evidence({ shortAddedUsd: 240000, shortAddingWallets: 1, longAddingWallets: 1 }), now).direction).toBe('mixed');
  });

  it('does not interpret closing shorts as long additions', () => {
    expect(normalizeWhalePositionGrowth(evidence({ longAddedUsd: 0, longAddingWallets: 0, shortReducedUsd: 800000 }), now))
      .toMatchObject({ isEligible: true, direction: 'none', shortReducedUsd: 800000, longAddedUsd: 0 });
  });

  it('requires two time-separated observations and fresh complete response metadata', () => {
    for (const raw of [evidence({ verifiedThroughMs: now - 91000 }), evidence({ oldestObservationMs: now - 10000 }),
      evidence({ asOfMs: now - 91000 }), evidence({ verifiedThroughMs: now + 6000 }), evidence({ asOfMs: now + 6000 }),
      evidence({ oldestObservationMs: now - 800000 })]) {
      expect(normalizeWhalePositionGrowth(raw, now).isEligible).toBe(false);
    }
  });

  it('rejects position evidence for another asset', () => {
    expect(normalizeWhalePositionGrowth(evidence(), now, 'xyz:BTC').isEligible).toBe(false);
  });

  it('rejects impossible coverage, missing quantities and nonfinite amounts', () => {
    for (const raw of [evidence({ verifiedWallets: 3 }), evidence({ longAddingWallets: 3 }), evidence({ sampledWallets: 25 }),
      evidence({ longAddedUsd: NaN }), evidence({ shortReducedUsd: Infinity }), evidence({ longAddedUsd: -1 }),
      evidence({ longAddedUsd: 49999 }), evidence({ longAddingWallets: 0 }), evidence({ version: 1 }),
      evidence({ source: 'third-party' }), evidence({ longReducedUsd: undefined })]) {
      expect(normalizeWhalePositionGrowth(raw, now)).toMatchObject({ isEligible: false, direction: 'none', longAddedUsd: 0 });
    }
  });

  it('keeps partial sample coverage explicit and warming/errors unverified', () => {
    expect(normalizeWhalePositionGrowth(evidence({ status: 'partial', sampledWallets: 3 }), now))
      .toMatchObject({ status: 'partial', isEligible: true, verifiedWallets: 2, sampledWallets: 3 });
    for (const status of ['warming', 'unavailable', 'stale']) {
      expect(normalizeWhalePositionGrowth(evidence({ status, verifiedWallets: 0, longAddingWallets: 0 }), now).isEligible).toBe(false);
    }
  });

  it('adds an opposing-position WATCH conflict without modifying numeric intensity', () => {
    const plain = classifyOpportunity(base);
    expect(plain.setupDirection).toBe('long');
    const opposed = classifyOpportunity({ ...base, whaleFlowEntry: { positionGrowth: evidence({ longAddedUsd: 0,
      longAddingWallets: 0, shortAddedUsd: 250000, shortAddingWallets: 2 }) } });
    expect(opposed.score).toBe(plain.score);
    expect(opposed.setupEvidence.conflicts).toContain('opposing sampled whale position growth');
    expect(opposed.tacticalGuidance).toContain('Opposing sampled whale positions: net SHORT growth (+$250.00K) across 2 sampled wallets opposes the LONG candidate.');
    const coverage = { status: 'ready', requiredInputs: 5, availableInputs: 5, isProvisional: false, missingInputs: [] };
    expect(computeScannerRankingQuality({ ...opposed, dataReadiness: coverage })).toMatchObject({ priority: 3, status: 'watch' });
    const stale = classifyOpportunity({ ...base, whaleFlowEntry: { positionGrowth: evidence({ asOfMs: now - 91000,
      longAddedUsd: 0, longAddingWallets: 0, shortAddedUsd: 250000, shortAddingWallets: 2 }) } });
    expect(stale.setupEvidence.conflicts).not.toContain('opposing sampled whale position growth');
  });

  it('preserves signed-position metadata only on accepted flow epochs and revisions', () => {
    const market = {};
    const snapshot = { revision: 5, newestTimeMs: now, whalePositionGrowth: evidence() };
    expect(applyFlowSnapshot(market, 'BTC', snapshot, { marketEpoch: 2 })).toBe(true);
    expect(market.whaleFlowCache.get('BTC').positionGrowth).toEqual(evidence());
    expect(applyFlowSnapshot(market, 'BTC', { ...snapshot, revision: 4, whalePositionGrowth: evidence({ longAddedUsd: 1e6 }) }, { marketEpoch: 2 })).toBe(false);
    expect(market.whaleFlowCache.get('BTC').positionGrowth.longAddedUsd).toBe(250000);
    expect(isFlowSnapshotEligible(market, 'BTC', { acceptedTradeCoins: ['BTC'], marketEpoch: 3, marketState: 'connected' })).toBe(false);
  });

  it('does not promote an aligned sample or mutate caller evidence', () => {
    const raw = evidence(); const copy = structuredClone(raw);
    const plain = classifyOpportunity(base);
    const aligned = classifyOpportunity({ ...base, whaleFlowEntry: { positionGrowth: raw } });
    expect(aligned.score).toBe(plain.score);
    expect(raw).toEqual(copy);
    expect(aligned.setupEvidence.conflicts).not.toContain('opposing sampled whale position growth');
  });
});

describe('wallet growth audit', () => {
  it('does not promote accumulated small additions without a qualifying wallet addition', () => {
    const raw = evidence({ longAddedUsd: 0, longAddingWallets: 0, longNetUsd: 50000 });
    expect(normalizeWhalePositionGrowth(raw, now))
      .toMatchObject({ isEligible: true, direction: 'none', longNetUsd: 50000 });
  });
  it('uses net side growth after offsetting reductions, including small closes', () => {
    expect(normalizeWhalePositionGrowth(evidence({ longReducedUsd: 1e6 }), now))
      .toMatchObject({ isEligible: true, direction: 'none', longNetUsd: -750000 });
    expect(normalizeWhalePositionGrowth(evidence({ sampledWallets: 3, verifiedWallets: 3,
      longAddedUsd: 100000, longAddingWallets: 1, longNetUsd: 2000 }), now))
      .toMatchObject({ isEligible: true, direction: 'none', longAddedUsd: 100000, longNetUsd: 2000 });
  });

  it('does not add a WATCH conflict from shrinking opposing exposure', () => {
    const plain = classifyOpportunity(base);
    const reduced = classifyOpportunity({ ...base, whaleFlowEntry: { positionGrowth: evidence({
      longAddedUsd: 0, longAddingWallets: 0, shortAddedUsd: 100000, shortAddingWallets: 1, shortReducedUsd: 1e6 }) } });
    expect(reduced.score).toBe(plain.score);
    expect(reduced.setupEvidence.conflicts).not.toContain('opposing sampled whale position growth');
    expect(reduced.whaleData.positionGrowth.direction).toBe('none');
  });

  it('fails closed on legacy schema and contradictory status or amount counts', () => {
    for (const raw of [evidence({ version: 1 }), evidence({ longNetUsd: undefined }), evidence({ shortNetUsd: NaN }),
      evidence({ status: 'ready', sampledWallets: 3 }), evidence({ status: 'partial' }),
      evidence({ status: 'unavailable' }), evidence({ longAddedUsd: 50000, longAddingWallets: 2 }),
      evidence({ longNetUsd: 5000000 }), evidence({ shortAddedUsd: 100000, shortAddingWallets: 1 })]) {
      expect(normalizeWhalePositionGrowth(raw, now)).toMatchObject({ isEligible: false, direction: 'none' });
    }
  });

  it('uses the $50K net threshold and preserves measured short covering', () => {
    expect(normalizeWhalePositionGrowth(evidence({ longAddedUsd: 100000, longAddingWallets: 1,
      longReducedUsd: 50000 }), now).direction).toBe('long');
    expect(normalizeWhalePositionGrowth(evidence({ longAddedUsd: 100000, longAddingWallets: 1,
      longReducedUsd: 50001 }), now).direction).toBe('none');
    const covering = normalizeWhalePositionGrowth(evidence({ longAddedUsd: 0, longAddingWallets: 0,
      shortReducedUsd: 1e6 }), now);
    expect(covering).toMatchObject({ direction: 'none', longNetUsd: 0, shortNetUsd: -1e6 });
  });
});
