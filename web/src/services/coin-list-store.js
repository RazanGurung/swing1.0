// Independent persisted market lists. Each instance owns its cache/subscribers;
// the optional legacy key is read only when the current key is empty.
function isLoadableCoin(coin) {
  if (typeof coin !== 'string' || !coin) return false;
  const idx = coin.indexOf(':');
  return idx > 0 ? coin.substring(0, idx).toLowerCase() === 'xyz' : true;
}

export function createCoinListStore(storageKey, fallbackKey) {
  let cache = null;
  const subscribers = new Set();

  function load() {
    try {
      const stored = window.localStorage?.getItem(storageKey)
        || (fallbackKey ? window.localStorage?.getItem(fallbackKey) : null);
      if (!stored) return [];
      const parsed = JSON.parse(stored);
      return Array.isArray(parsed) ? [...new Set(parsed.filter(isLoadableCoin))] : [];
    } catch {
      return [];
    }
  }

  function ensureLoaded() {
    if (cache === null) cache = load();
    return cache;
  }

  function persist() {
    try { window.localStorage?.setItem(storageKey, JSON.stringify(cache)); } catch {}
  }

  function notify() {
    subscribers.forEach(cb => {
      try { cb(); } catch {} // One subscriber must not interrupt other listeners.
    });
  }

  return {
    get() { return [...ensureLoaded()]; },
    has(coin) { return !!coin && ensureLoaded().includes(coin); },
    add(coin) {
      if (!isLoadableCoin(coin)) return;
      ensureLoaded();
      if (cache.includes(coin)) return;
      cache.push(coin);
      persist();
      notify();
    },
    remove(coin) {
      if (!coin) return;
      ensureLoaded();
      const next = cache.filter(c => c !== coin);
      if (next.length === cache.length) return;
      cache = next;
      persist();
      notify();
    },
    clear() {
      cache = [];
      persist();
      notify();
    },
    subscribe(cb) {
      if (typeof cb !== 'function') return () => {};
      subscribers.add(cb);
      return () => subscribers.delete(cb);
    },
  };
}
