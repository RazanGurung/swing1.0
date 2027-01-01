import { expect, it } from 'vitest';
import { readCandleProof, candleProofStatus, candleRepairOutcome } from '../chart-candle-proof.js';

it('keeps receipt and server verification clocks separate, including clock skew', () => {
  const proof = readCandleProof({ verifiedThroughMs: 1000000, candleProvenance: { serverTimeMs: 1000100, coverageStartMs: 100, liveMaxAgeMs: 1000 } }, 2000000);
  expect(candleProofStatus(proof, 2000000)).toBe('verified');
  expect(candleProofStatus(proof, 2002000)).toBe('stale');
  expect(candleProofStatus(readCandleProof([]))).toBe('unknown');
});

it('requires coverage through the repair target and explicit evidence for retention loss', () => {
  const proof = { coverageStartMs: 100, verifiedThroughMs: 1000, gapFromMs: 0 };
  expect(candleRepairOutcome(proof, 200, 1000)).toBe('verified');
  expect(candleRepairOutcome(proof, 200, 1001)).toBe('pending');
  expect(candleRepairOutcome({ ...proof, gapFromMs: 300 }, 200, 1000)).toBe('pending');
  expect(candleRepairOutcome({ ...proof, coverageStartMs: 500 }, 200, 1000)).toBe('pending');
  expect(candleRepairOutcome({ ...proof, coverageStartMs: 500, truncatedBeforeMs: 500 }, 200, 1000)).toBe('unavailable');
});
