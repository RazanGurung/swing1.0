export const RECOVERY_GATE_NAMES = [
 'ready rebuilt backend',
 'ordered intent, socket replacement, teardown, and capacity',
 'failed subscription recovers without a click or reload',
 'rapid selection changes settle on the intended live chart',
 'upstream status recovery repairs candles without replacing the browser socket',
 'delayed live history cannot roll back a newer exchange candle',
 'downstream reconnect restores selection and live order book',
 'no unexpected runtime, HTTP, or trading-mutation errors',
];

export function recoverySmokeStatus(gates, errors = []) {
 const names = new Set(gates.map(g => g.name));
 return errors.length === 0 && gates.length === RECOVERY_GATE_NAMES.length
   && names.size === gates.length && RECOVERY_GATE_NAMES.every(name => names.has(name))
   && gates.every(g => g.status === 'passed') ? 'passed' : 'failed';
}

export function isIsolatedSmokeApp(url) {
 return ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
   && ['http:', 'https:'].includes(url.protocol) && !!url.port && url.port !== '5001'
   && !url.username && !url.password;
}

export function isBlockedMutation(request, policy) {
 const path = new URL(request.url).pathname;
 return policy.some(route => route.auditIntercept && route.method === request.method && route.route === path);
}

// Self-contained so the same predicate can be evaluated in the real browser.
export function candleRegressed(baseline, current) {
 const seconds = t => Number(t) > 1e11 ? Math.floor(Number(t) / 1000) : Number(t);
 if (!current || !Number.isFinite(seconds(current.t))) return true;
 const a = seconds(baseline.t), b = seconds(current.t);
 return b < a || b === a && ['n', 'v'].some(key => {
   const before = Number(baseline[key]), after = Number(current[key]);
   return Number.isFinite(before) && (!Number.isFinite(after) || after < before);
 });
}
