export const SCANNER_REVISION = '2026-10-13-scanner-accuracy';
export const SOURCE_MAX_AGE_MS = 15 * 60_000;
export const FOUR_HOURS_MS = 4 * 60 * 60_000;

export function sourceEligibility(meta, now = Date.now()) {
  const verifiedAt = Number(meta?.verifiedAt) || 0;
  const maxAge = Math.min(SOURCE_MAX_AGE_MS, Number(meta?.maxAgeMs) || SOURCE_MAX_AGE_MS);
  const ageMs = verifiedAt ? now - verifiedAt : null;
  let reason = 'verified';
  if (!verifiedAt) reason = 'missing verification';
  else if (verifiedAt > now) reason = 'future verification';
  else if (Number(meta?.gapFromMs) > 0) reason = 'unverified gap';
  else if (ageMs >= maxAge) reason = 'verification expired';
  else if (verifiedAt < Math.floor(now / FOUR_HOURS_MS) * FOUR_HOURS_MS) reason = 'boundary finalization pending';
  else if (Number(meta?.verifiedFromMs) > Math.floor(now / FOUR_HOURS_MS) * FOUR_HOURS_MS - FOUR_HOURS_MS) reason = 'closed-bar range verification pending';
  return { eligible: reason === 'verified', reason, verifiedAt, ageMs, maxAgeMs: maxAge };
}

export function validCandle(row) {
  const o = Number(row?.o ?? row?.open), h = Number(row?.h ?? row?.high);
  const l = Number(row?.l ?? row?.low), c = Number(row?.c ?? row?.close);
  const v = Number(row?.v ?? row?.volume);
  return Number.isFinite(o) && Number.isFinite(h) && Number.isFinite(l) && Number.isFinite(c) && Number.isFinite(v)
    && o > 0 && l > 0 && h >= l && o >= l && o <= h && c >= l && c <= h && v >= 0;
}
