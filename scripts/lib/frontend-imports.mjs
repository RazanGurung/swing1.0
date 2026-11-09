// Parse static and lazy imports separately; lazy call paths are not ESM cycles.
import { readdir, readFile } from 'node:fs/promises';
import { dirname, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { init, parse } from '../../web/node_modules/es-module-lexer/dist/lexer.js';

export async function analyzeFrontendImports(root) {
  await init;
  root = resolve(root);
  const graph = new Map(), dynamicImports = [];
  for (const path of await readdir(resolve(root, 'web/src'), { recursive: true })) {
    if (!path.endsWith('.js') || path.includes('__tests__/') || path.includes('test-utils/')) continue;
    const file = resolve(root, 'web/src', path), edges = [];
    for (const item of parse(await readFile(file, 'utf8'))[0]) {
      if (!item.n?.startsWith('.')) continue;
      const target = resolve(dirname(file), item.n);
      if (item.d === -1) edges.push(target);
      else if (item.d >= 0) dynamicImports.push({ from: relative(root, file), to: relative(root, target) });
    }
    graph.set(file, edges);
  }
  let index = 0;
  const seen = new Map(), low = new Map(), stack = [], active = new Set(), cycles = [];
  function visit(file) {
    seen.set(file, index); low.set(file, index++); stack.push(file); active.add(file);
    for (const child of graph.get(file)) {
      if (!graph.has(child)) continue;
      if (!seen.has(child)) { visit(child); low.set(file, Math.min(low.get(file), low.get(child))); }
      else if (active.has(child)) low.set(file, Math.min(low.get(file), seen.get(child)));
    }
    if (low.get(file) === seen.get(file)) {
      const group = []; let child;
      do { child = stack.pop(); active.delete(child); group.push(relative(root, child)); } while (child !== file);
      if (group.length > 1 || graph.get(file).includes(file)) cycles.push(group.sort());
    }
  }
  for (const file of graph.keys()) if (!seen.has(file)) visit(file);
  return { modules: graph.size, staticCycles: cycles, dynamicImports };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  console.log(JSON.stringify(await analyzeFrontendImports(process.argv[2] || fileURLToPath(new URL('../../', import.meta.url)))));
}
