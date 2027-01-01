// Recovers once from a stale bundle. After a release the HTML entry point is always fetched fresh (no-store) and points at the new hashed files, but a tab that was
// opened BEFORE the release may still ask for a chunk that no longer exists, and a failed chunk request must never leave a blank page. On such a failure the page is reloaded ONCE
// per session window so it picks up the new entry point. Only a reload happens: localStorage (preferences, authentication) and sessionStorage other than this one guard key are never touched.
const KEY = 'jev.chunkRecovery.at';
const WINDOW_MS = 60_000;
const PATTERN = /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Unable to preload CSS|ChunkLoadError/i;

export function isStaleChunkError(reason) {
  const text = String((reason && (reason.message || reason.reason)) || reason || '');
  return PATTERN.test(text);
}

export function recoverFromStaleChunk(reason, { storage = globalThis.sessionStorage, now = Date.now, reload = () => globalThis.location.reload() } = {}) {
  if (!isStaleChunkError(reason)) return false;
  let last = 0;
  try { last = Number(storage.getItem(KEY)) || 0; } catch { /* storage unavailable: treat as never reloaded, but still bounded below */ }
  if (now() - last < WINDOW_MS) return false;                       // already reloaded a moment ago: do not loop
  try { storage.setItem(KEY, String(now())); } catch { return false; }  // cannot record the guard: do not risk a reload loop
  reload();
  return true;
}

export function installChunkRecovery(target = globalThis) {
  if (!target || typeof target.addEventListener !== 'function') return;
  target.addEventListener('unhandledrejection', (event) => { recoverFromStaleChunk(event && event.reason); });
  target.addEventListener('vite:preloadError', (event) => { recoverFromStaleChunk(event && (event.payload || event)); });
}
