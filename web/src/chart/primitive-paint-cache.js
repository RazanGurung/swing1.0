// Reuse one primitive's geometry and styles while its data and coordinates are
// unchanged. Replay on the original context: grouping translucent/antialiased
// shapes into an intermediate bitmap changes overlapping pixels.
function createPrimitivePaintCache() {
  let commands = null;
  let previousKey = null;
  let width = 0;
  let height = 0;

  function clear() { commands = previousKey = null; }

  function draw({ context, bitmapSize, key, paint }) {
    const sameSize = width === bitmapSize?.width && height === bitmapSize?.height;
    const sameKey = previousKey?.length === key.length && key.every((value, i) => Object.is(value, previousKey[i]));
    if (commands && sameSize && sameKey) {
      for (const [method, name, value] of commands) {
        if (method) context[name](...value);
        else context[name] = value;
      }
      return;
    }
    clear();
    const recorded = [];
    let oversized = false;
    const record = command => {
      // A pathological zoom/history must not retain an unlimited display list.
      if (recorded.length >= 100_000) oversized = true;
      if (!oversized) recorded.push(command);
    };
    const recorder = new Proxy(context, {
      get(target, name) {
        const value = Reflect.get(target, name, target);
        if (typeof value !== 'function') return value;
        return (...args) => {
          record([true, name, args]);
          return value.apply(target, args);
        };
      },
      set(target, name, value) {
        record([false, name, value]);
        Reflect.set(target, name, value, target);
        return true;
      },
    });
    paint(recorder);
    if (oversized) return;
    commands = recorded;
    previousKey = key;
    width = bitmapSize?.width;
    height = bitmapSize?.height;
  }

  return { draw, clear };
}

export { createPrimitivePaintCache };
