import test from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { analyzeFrontendImports } from './frontend-imports.mjs';

test('production static imports stay acyclic; lazy runtime imports remain explicit', async () => {
  const result = await analyzeFrontendImports(fileURLToPath(new URL('../../', import.meta.url)));
  assert.deepEqual(result.staticCycles, []);
  assert(result.modules > 0);
  assert(result.dynamicImports.length > 0);
});
