// Hyperliquid uses B for bids and A for asks in fills. Legacy labels and
// direction-only exports are accepted; unknown sides remain unknown.
export function getFillSide(fill) {
  const side = String(fill?.side || fill?.sideLabel || '').trim().toLowerCase();
  if (['b', 'buy', 'long'].includes(side)) return 'buy';
  if (['a', 's', 'sell', 'short'].includes(side)) return 'sell';
  if (side) return null;
  const dir = String(fill?.dir || '').trim().toLowerCase();
  if (['buy', 'open long', 'close short'].includes(dir)) return 'buy';
  if (['sell', 'open short', 'close long'].includes(dir)) return 'sell';
  return null;
}
