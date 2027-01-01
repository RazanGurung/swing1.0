// Public market snapshots only. Wallet/account data never enters this channel.
export function createMarketChromeChannel({ createChannel = () => new window.BroadcastChannel('pez:market-chrome:v1'), applySnapshot, now = () => Date.now() } = {}) {
  let channel = null;
  try { channel = createChannel(); } catch {}
  let leader = false;
  const latest = new Map();
  const kinds = new Set(['changes', 'movers', 'mispricing']);
  if (channel) channel.onmessage = ({ data }) => {
    if (data?.type === 'request' && leader) {
      for (const snapshot of latest.values()) channel.postMessage(snapshot);
      return;
    }
    if (leader || data?.type !== 'snapshot' || !kinds.has(data.kind) || !Number.isFinite(data.asOf)
      || data.asOf < (latest.get(data.kind)?.asOf || 0)) return;
    latest.set(data.kind, data);
    Promise.resolve(applySnapshot?.(data.kind, data.value)).catch(() => {});
  };
  return {
    supported: !!channel,
    setLeader(value) {
      leader = !!value;
      if (!leader) channel?.postMessage({ type: 'request' });
    },
    requestSnapshots() { channel?.postMessage({ type: 'request' }); },
    publish(kind, value) {
      if (!leader || !channel || !kinds.has(kind)) return;
      const snapshot = { type: 'snapshot', kind, value, asOf: now() };
      latest.set(kind, snapshot);
      channel.postMessage(snapshot);
    },
    close() { channel?.close(); latest.clear(); },
  };
}
