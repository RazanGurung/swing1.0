// Compare only fully closed, requested buckets. Hyperliquid can return the
// bucket preceding an unaligned start, which is outside our HTTP range contract.
export function compareClosedHistory(local, exchange, { startTime, throughTime, width }) {
  const byTime = new Map(local.map(row => [Number(row.t), row]));
  const differences = [];
  let compared = 0;
  for (const row of exchange) {
    const time = Number(row.t);
    if (time < startTime || time + width > throughTime) continue;
    compared++;
    const resident = byTime.get(time);
    if (!resident) {
      differences.push({ time, missing: true });
      continue;
    }
    for (const field of ['o', 'h', 'l', 'c', 'v', 'n']) {
      if (Number(resident[field]) !== Number(row[field])) {
        differences.push({ time, field, local: resident[field], exchange: row[field] });
      }
    }
  }
  return { compared, differences };
}
