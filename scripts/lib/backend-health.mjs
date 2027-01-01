// /health caches a probe for ten seconds. Wait for a healthy observation,
// while retaining strict failure for a backend that stays degraded/unready.
export async function waitForHealthyBackend(readHealth, {
  timeoutMs = 45000, intervalMs = 1000, now = Date.now,
  sleep = ms => new Promise(resolve => setTimeout(resolve, ms)),
} = {}) {
  const deadline = now() + timeoutMs;
  let last;
  do {
    try {
      last = await readHealth();
      if (last.status === 200 && last.value?.status === 'ok'
        && last.value?.ready === true && last.value?.market_websocket === true) return last;
    } catch (error) { last = { error: String(error) }; }
    if (now() >= deadline) break;
    await sleep(Math.min(intervalMs, deadline - now()));
  } while (now() <= deadline);
  throw Error(`Backend did not become healthy within ${timeoutMs}ms: ${JSON.stringify(last)}`);
}
