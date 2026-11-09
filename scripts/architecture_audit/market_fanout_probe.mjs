// Passive shared-frame probe against a credentials-free isolated release.
const origin = process.env.PEZ_URL || 'http://127.0.0.1:5002';
const url = new URL(origin);
if (url.hostname !== '127.0.0.1' || !url.port || url.port === '5001') throw Error('Use an isolated loopback server outside port 5001');
const sockets = [], frames = [new Map(), new Map()];
const channels = new Set(['allMids', 'l2Book', 'bbo', 'trades', 'candle']);
const errors = [];
try {
  for (let index = 0; index < 2; index++) {
    const clientId = `efficiency-probe-${Date.now()}-${index}`;
    const socket = new WebSocket(`${origin.replace(/^http/, 'ws')}/api/market-stream?clientId=${clientId}`);
    sockets.push(socket);
    socket.addEventListener('message', event => {
      try {
        const text = String(event.data), message = JSON.parse(text);
        if (channels.has(message.channel) && !message.data?.snapshot && message.eventId > 0) {
          frames[index].set(message.eventId, { text, channel: message.channel });
          if (frames[index].size > 2048) frames[index].delete(frames[index].keys().next().value);
        }
      } catch (error) { errors.push(error.message); }
    });
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error('Market socket open timeout')), 10_000);
      socket.addEventListener('open', () => { clearTimeout(timer); resolve(); }, { once: true });
      socket.addEventListener('error', () => { clearTimeout(timer); reject(Error('Market socket failed')); }, { once: true });
    });
    const response = await fetch(`${origin}/api/market-subscribe`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, signal: AbortSignal.timeout(10_000),
      body: JSON.stringify({ clientId, coin: 'BTC', interval: '4h', tradeCoins: ['BTC'] }) });
    if (!response.ok) throw Error(`Market subscription HTTP ${response.status}`);
  }
  await new Promise(resolve => setTimeout(resolve, 15_000));
  const sharedChannels = {}, mismatches = [];
  let sharedEvents = 0;
  for (const [eventId, first] of frames[0]) {
    const second = frames[1].get(eventId);
    if (!second) continue;
    sharedEvents++;
    sharedChannels[first.channel] = (sharedChannels[first.channel] || 0) + 1;
    if (first.text !== second.text) mismatches.push(eventId);
  }
  const result = { ok: sharedEvents >= 10 && sharedChannels.allMids > 0 && !mismatches.length && !errors.length,
    sharedEvents, sharedChannels, mismatches, errors, frames: frames.map(map => map.size),
    qualification: 'Two live market sockets on the isolated release; no signing credentials or trading mutations.' };
  console.log(JSON.stringify(result, null, 2));
  if (!result.ok) process.exitCode = 1;
} finally {
  for (const socket of sockets) socket.close();
}
