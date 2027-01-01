import { afterEach, describe, expect, it } from 'vitest';
import { rvwapSourceCache, rvwapSourceMetaCache } from '../../state/store.js';
import { classifyOpportunity, computeWhaleFlowScore, evaluateMarketUniverse, getFreshCvdValue } from '../scanner-service.js';
import { mergeClosedCvdReadings } from '../cvd-alert-monitor.js';
import { sourceEligibility } from '../scanner-source-policy.js';
import {
  SCANNER_SOURCE_LOOKBACK_MS,
  RVWAP_SOURCE_LOOKBACK_MS,
  RVWAP_SCANNER_HYDRATION_LIMIT,
} from '../rvwap-source-service.js';

const now = 1_800_000_000_000;
const width = 14_400_000;
const base = { coin: 'REPAIR', currentPx: 100, markPx: 100, change24h: 1, dayNtlVlm: 80e6, oi: 60e6 };
const bars = () => Array.from({ length: 550 }, (_, i) => ({ t: now - (550 - i) * width, o: 100, h: 101, l: 99, c: 100, v: 10 }));
function evaluate(rows, meta = { verifiedAt: now }, at = now) {
  rvwapSourceCache.set('REPAIR', rows);
  rvwapSourceMetaCache.set('REPAIR', meta);
  let captured;
  const result = evaluateMarketUniverse({ assetSnapshots: { REPAIR: { markPx: 100, change: 1, dayNtlVlm: 80e6, oi: 60e6, ath: 150, atl: 50 } },
    cvdReadings: { REPAIR: { value: 0, barTime: (at - 3_600_000) / 1000 } }, minScore: 0, now: at,
    onEvaluation: value => { captured = value; } })[0];
  return { result, captured };
}
afterEach(() => { rvwapSourceCache.delete('REPAIR'); rvwapSourceMetaCache.delete('REPAIR'); });

describe('scanner source and evidence repair', () => {
  it('recomputes the closed-session basis from the live scanner price and expires stale rows', () => {
    const row = { coin: 'REPAIR', sessionState: 'overnight', sessionCloseMs: now - 3_600_000,
      asOfMs: now - 15_000, closePx: 100, markPx: 110, deviationPct: 10 };
    const scan = (currentPx, stockMispricing = [row], at = now) => evaluateMarketUniverse({
      assetSnapshots: { REPAIR: { markPx: 110, change: 0, dayNtlVlm: 80e6, oi: 60e6 } },
      allMids: { REPAIR: currentPx }, stockMispricing, minScore: 0, now: at,
    })[0];
    expect(scan(100).mispricingDeviation).toBe(0);
    expect(scan(100).mispricingScore).toBe(0);
    expect(scan(105).mispricingDeviation).toBe(5);
    expect(scan(105).mispricingScore).toBeGreaterThan(0);
    expect(scan(105, [row], now + 60_001).mispricingScore).toBe(0);
    expect(scan(105, [{ ...row, sessionState: 'open' }]).mispricingScore).toBe(0);
    expect(scan(105, [{ ...row, sessionCloseMs: now + 1 }]).mispricingScore).toBe(0);
  });

  it('keeps ALL trade flow out of whale classifications', () => {
    const result = classifyOpportunity({ ...base, flowEntry: { buyVol: 20e6, sellVol: 1e6 } });
    expect(result.whaleScore).toBe(0);
    expect(result.archetype).not.toContain('WHALE');
    expect(result.whaleData.generalFlow.side).toBe('buyers');
  });

  it('attributes a same-side print that wins the score to its own notional', () => {
    const result = classifyOpportunity({ ...base, whaleFlowEntry: { buyVol: 100e3 },
      activeIndicators: { lastWhaleMarker: { price: 100, isBuy: true, notional: 2e6 } } });
    expect(result.whaleData).toMatchObject({ score: 85, flowScore: 52, evidenceSource: 'print', directionalNotional: 2e6 });
    expect(result.triggerTag).toContain('$2.00M');
    expect(result.setupEvidence).toMatchObject({ kind: 'print', direction: 'long', notional: 2e6 });
  });

  it('does not claim absorption or CVD from seller-dominant flow and price proximity', () => {
    const result = classifyOpportunity({ ...base, whaleFlowEntry: { buyVol: 1e6, sellVol: 20e6 },
      activeIndicators: { lastWhaleMarker: { price: 99, isBuy: false, notional: 100e3 } } });
    expect(result.archetype).toBe('WHALE DISTRIBUTION');
    expect(result.triggerTag).not.toContain('CVD');
    expect(result.setupDirection).toBe('short');
  });

  it('requires observed buyer flow for the sell-print absorption candidate', () => {
    const result = classifyOpportunity({ ...base, flowEntry: { buyVol: 5e6, sellVol: 1e6 },
      activeIndicators: { lastWhaleMarker: { price: 99, isBuy: false, notional: 100e3 } } });
    expect(result.archetype).toBe('ABSORPTION LONG');
    expect(result.triggerTag).toContain('Whale absorb');
    expect(result.setupEvidence.kind).toBe('sell-print-and-trade-flow');
    expect(result.tacticalGuidance).toContain('Possible');
  });

  it('does not infer a Jev trade direction for neutral activity', () => {
    const plain = classifyOpportunity({ ...base, change24h: 0.2 });
    const withJev = classifyOpportunity({ ...base, change24h: 0.2, activeJevSignal: { coin: 'REPAIR', action: 'BUY', conviction: 1 } });
    expect(plain.setupDirection).toBe('neutral');
    expect(withJev.score).toBe(plain.score);
  });

  it('rejects invalid flow notionals and malformed whale markers', () => {
    expect(computeWhaleFlowScore({ whaleFlowEntry: { buyVol: Infinity, sellVol: -1 }, activeWhaleMarker: { price: Infinity, notional: 2e6, isBuy: true } }).score).toBe(0);
    expect(computeWhaleFlowScore({ activeWhaleMarker: { price: 100, notional: 5000, isBuy: true } }).score).toBe(0);
  });

  it('rejects malformed interior history instead of claiming full coverage', () => {
    const rows = bars();
    rows[rows.length - 10] = { ...rows.at(-10), h: 0, l: 0, c: 0 };
    const { result } = evaluate(rows);
    expect(result.dataReadiness.status).toBe('provisional');
    expect(result.activeIndicators?.vwap30d ?? null).toBeNull();
  });

  it('keeps invalid gaps provisional without an explicit upstream coverage proof', () => {
    const rows = bars().filter((_, i) => i % 7 !== 0);
    expect(evaluate(rows).result.activeIndicators?.vwap90d ?? null).toBeNull();
  });

  it('supports sparse time windows only with verified requested-range coverage', () => {
    const rows = bars().filter((_, i) => i % 7 !== 0);
    const { result } = evaluate(rows, { verifiedAt: now, coverageStartMs: now - 600 * 86_400_000, gapFromMs: 0 });
    expect(result.activeIndicators.vwap90d).toBe(100);
    expect(result.dataReadiness.status).toBe('ready');
  });

  it('expires forming volume before verified closed history', () => {
    const rows = [...bars(), { t: now, T: now + width - 1, o: 100, h: 110, l: 99, c: 110, v: 1000 }];
    const { result, captured } = evaluate(rows, { verifiedAt: now, tailUpdatedAt: now }, now + 120_001);
    expect(captured.sourceContext.candleSourceFresh).toBe(true);
    expect(captured.sourceContext.indicatorQuality.liveEstimate).toBe(false);
    expect(result.activeIndicators.vwap7d).toBe(100);
  });

  it('reports an expired verification reason in diagnostics', () => {
    const { captured } = evaluate(bars(), { verifiedAt: now - 900_001 });
    expect(captured.sourceContext.candleEligibility.reason).toBe('verification expired');
  });

  it('uses lightweight scanner diagnostics', () => {
    rvwapSourceCache.set('REPAIR', bars());
    rvwapSourceMetaCache.set('REPAIR', { verifiedAt: now });
    let captured;
    evaluateMarketUniverse({
      assetSnapshots: { REPAIR: { markPx: 100, change: 1, dayNtlVlm: 80e6, oi: 60e6 } },
      minScore: 0, now,
      onEvaluation: value => { captured = value; },
    });
    expect(captured.sourceContext).toMatchObject({
      scannerRevision: expect.any(String), candleEligibility: expect.any(Object),
      candleSourceMeta: { verifiedAt: now }, indicatorQuality: { liveEstimate: false },
    });
    expect(captured.sourceContext.rawCandles).toBeUndefined();
    expect(captured.sourceContext.cvdSource).toBeUndefined();
  });

  it('never finalizes a boundary using response receipt time', () => {
    expect(sourceEligibility({ verifiedAt: now - 1, loadedAt: now + 1 }, now + 1).reason).toBe('boundary finalization pending');
    expect(sourceEligibility({ verifiedAt: now + 1 }, now).reason).toBe('future verification');
  });

  it('requires a known REST range to include the preceding partial bar', () => {
    expect(sourceEligibility({ verifiedAt: now + 1000, verifiedFromMs: now }, now + 2000).reason).toBe('closed-bar range verification pending');
    expect(sourceEligibility({ verifiedAt: now + 1000, verifiedFromMs: now - 14_400_000 }, now + 2000).eligible).toBe(true);
  });

  it('excludes provisional CVD and permits its finalized same-bar replacement once', () => {
    const cache = new Map();
    const barTime = (now - 3_600_000) / 1000;
    expect(mergeClosedCvdReadings(cache, [{ coin: 'REPAIR', barTime, value: 0.7, finalized: false }])).toBe(0);
    expect(getFreshCvdValue(cache.get('REPAIR'), now)).toBeNull();
    expect(mergeClosedCvdReadings(cache, [{ coin: 'REPAIR', barTime, value: 0, finalized: true, deltaMethod: 'composite-ohlcv' }])).toBe(1);
    expect(getFreshCvdValue(cache.get('REPAIR'), now)).toBe(0);
    expect(mergeClosedCvdReadings(cache, [{ coin: 'REPAIR', barTime, value: 1, finalized: true }])).toBe(0);
    expect(getFreshCvdValue({ value: 2, barTime }, now)).toBeNull();
  });

  it('decouples scanner 4h hydration lookback from active chart 600d lookback', () => {
    const DAY_MS = 86_400_000;
    expect(SCANNER_SOURCE_LOOKBACK_MS).toBe(190 * DAY_MS);
    expect(RVWAP_SOURCE_LOOKBACK_MS).toBe(600 * DAY_MS);
    expect(RVWAP_SCANNER_HYDRATION_LIMIT).toBeGreaterThanOrEqual(150);
  });

});
