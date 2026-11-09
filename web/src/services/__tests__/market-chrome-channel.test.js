import { describe, expect, it, vi } from 'vitest';
import { createMarketChromeChannel } from '../market-chrome-channel.js';

function bus() {
  const channels = [];
  return () => {
    const channel = { onmessage: null, close: vi.fn(), postMessage: data => channels.forEach(other => { if (other !== channel) other.onmessage?.({ data: structuredClone(data) }); }) };
    channels.push(channel); return channel;
  };
}

describe('public market chrome sharing', () => {
  it('delivers snapshots and replays all three public families to a joining follower', () => {
    const createChannel = bus(); const apply = vi.fn();
    const leader = createMarketChromeChannel({ createChannel, now: () => 100 }); leader.setLeader(true);
    leader.publish('movers', { gainers: [{ coin: 'BTC' }], losers: [] });
    leader.publish('changes', { BTC: { change: '1.2' } });
    leader.publish('mispricing', [{ coin: 'xyz:CL' }]);
    leader.publish('account', { privateKey: 'never sent' });
    const follower = createMarketChromeChannel({ createChannel, applySnapshot: apply }); follower.setLeader(false);
    expect(apply.mock.calls.map(([kind]) => kind)).toEqual(['movers', 'changes', 'mispricing']);
    expect(apply.mock.calls[0][1].gainers[0].coin).toBe('BTC');
  });
  it('ignores late snapshots and enables independent polling when channels are unavailable', () => {
    let transport;
    const apply = vi.fn();
    const service = createMarketChromeChannel({ createChannel: () => transport = { postMessage: vi.fn(), close: vi.fn() }, applySnapshot: apply });
    transport.onmessage({ data: { type: 'snapshot', kind: 'changes', value: { BTC: '2' }, asOf: 200 } });
    transport.onmessage({ data: { type: 'snapshot', kind: 'changes', value: { BTC: '1' }, asOf: 100 } });
    expect(apply).toHaveBeenCalledTimes(1);
    service.setLeader(true);
    transport.onmessage({ data: { type: 'snapshot', kind: 'changes', value: {}, asOf: 300 } });
    expect(apply).toHaveBeenCalledTimes(1);
    expect(createMarketChromeChannel({ createChannel: () => { throw new Error('unavailable'); } }).supported).toBe(false);
  });
});
