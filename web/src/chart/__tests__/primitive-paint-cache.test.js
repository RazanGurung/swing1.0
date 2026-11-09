import { describe, expect, it, vi } from 'vitest';
import { createPrimitivePaintCache } from '../primitive-paint-cache.js';

function fixture() {
  const operations = [];
  const context = {
    fillRect: (...args) => operations.push(['fill', context.fillStyle, ...args]),
    save: () => operations.push(['save']),
    restore: () => operations.push(['restore']),
  };
  const paint = vi.fn(ctx => {
    ctx.save(); ctx.fillStyle = '#12345680'; ctx.fillRect(1, 2, 3, 4); ctx.restore();
  });
  const cache = createPrimitivePaintCache();
  const draw = (key = [1, 2], bitmapSize = { width: 800, height: 400 }) =>
    cache.draw({ context, bitmapSize, key, paint });
  return { operations, paint, cache, draw };
}

describe('primitive paint retention and invalidation', () => {
  it('replays the same ordered operations without recalculating unchanged geometry', () => {
    const { operations, paint, draw } = fixture();
    const source = [];
    draw([source, 2]);
    const expected = operations.slice();
    for (let i = 0; i < 1000; i++) draw([source, 2]);
    expect(paint).toHaveBeenCalledTimes(1);
    expect(operations).toHaveLength(3003);
    expect(operations.slice(-3)).toEqual(expected);
    draw([source, 3]); draw([[], 3]); draw([source, 3], { width: 600, height: 300 });
    expect(paint).toHaveBeenCalledTimes(4);
  });

  it('releases retained operations on detach', () => {
    const { cache, paint, draw } = fixture();
    draw(); cache.clear(); draw();
    expect(paint).toHaveBeenCalledTimes(2);
  });

  it('does not retain an oversized display list', () => {
    const { draw, paint } = fixture();
    paint.mockImplementation(ctx => { for (let i = 0; i < 100001; i++) ctx.fillRect(1, 2, 3, 4); });
    draw(); draw();
    expect(paint).toHaveBeenCalledTimes(2);
  });

  it('retries painting after an error instead of replaying a partial result', () => {
    const { draw, paint } = fixture();
    paint.mockImplementationOnce(() => { throw Error('paint failed'); });
    expect(() => draw()).toThrow('paint failed'); draw();
    expect(paint).toHaveBeenCalledTimes(2);
  });
});
