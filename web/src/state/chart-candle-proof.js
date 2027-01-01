// Coverage/verification evidence is independent of quote freshness and rows.
export function readCandleProof(rows, receivedAt = Date.now()) {
  const raw = rows?.candleProvenance || {};
  const number = key => Math.max(0, Number(raw[key]) || 0);
  return {
    hasEvidence: Number(rows?.verifiedThroughMs) > 0
      || ['verifiedThroughMs', 'serverTimeMs', 'coverageStartMs', 'gapFromMs'].some(key => number(key) > 0),
    verifiedFromMs: number('verifiedFromMs'),
    verifiedThroughMs: Math.max(0, Number(rows?.verifiedThroughMs ?? raw.verifiedThroughMs) || 0),
    coverageStartMs: number('coverageStartMs'),
    gapFromMs: number('gapFromMs'),
    fetchedAtMs: number('fetchedAtMs'),
    revision: number('revision'),
    serverTimeMs: number('serverTimeMs'),
    truncatedBeforeMs: number('truncatedBeforeMs'),
    maxAgeMs: number('maxAgeMs') || 900_000,
    liveMaxAgeMs: number('liveMaxAgeMs') || 120_000,
    receivedAt,
  };
}

export function candleProofStatus(proof, now = Date.now()) {
  if (!(proof?.verifiedThroughMs > 0)) return 'unknown';
  const serverNow = (proof.serverTimeMs || proof.receivedAt) + Math.max(0, now - proof.receivedAt);
  const age = serverNow - proof.verifiedThroughMs;
  return !proof.gapFromMs && age >= -5000 && age <= proof.liveMaxAgeMs ? 'verified' : 'stale';
}

export function candleRepairOutcome(proof, fromMs, throughMs) {
  if (!proof || !(fromMs > 0) || !(throughMs >= fromMs)) return 'pending';
  const coverageFrom = proof.coverageStartMs || proof.verifiedFromMs;
  if (!proof.gapFromMs && coverageFrom > 0 && coverageFrom <= fromMs
    && proof.verifiedThroughMs >= throughMs) return 'verified';
  // Only the backend's explicit cap evidence can make retention terminal.
  if (proof.truncatedBeforeMs > fromMs && proof.verifiedThroughMs >= throughMs) return 'unavailable';
  return 'pending';
}
