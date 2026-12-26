#!/usr/bin/env node
// Explicit archive preparation; ordinary builds retain older open-tab assets.
import { readFile, readdir, stat, unlink } from 'node:fs/promises';
import { dirname, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { init, parse } from '../web/node_modules/es-module-lexer/dist/lexer.js';

export async function pruneDist(directory, { write = false } = {}) {
  const root = resolve(directory);
  const shell = await readFile(resolve(root, 'index.html'), 'utf8');
  const queue = [...shell.matchAll(/(?:src|href)=["'](\/dist\/[^"'?#]+\.(?:js|css))["']/g)]
    .map(match => match[1].slice('/dist/'.length));
  if (!queue.some(path => path.endsWith('.js'))) throw Error('No bundled JavaScript entry in dist/index.html');
  const current = new Set(['index.html']);
  await init;
  const local = (name, owner) => {
    const path = name.startsWith('/dist/') ? resolve(root, name.slice('/dist/'.length)) : resolve(root, dirname(owner), name);
    // relative() uses the platform separator; normalise it so Windows behaves like POSIX. A backslash inside the
    // asset name itself is still refused on every platform.
    const target = relative(root, path).split(sep).join('/');
    if (target.startsWith('..') || target === '' || target.includes('\\') || name.includes('\\')) throw Error(`Asset escapes dist: ${name}`);
    return target;
  };
  while (queue.length) {
    const owner = queue.pop();
    const path = local('/dist/' + owner, 'index.html');
    if (current.has(path)) continue;
    current.add(path);
    const source = await readFile(resolve(root, path), 'utf8');
    if (path.endsWith('.js')) {
      for (const item of parse(source)[0]) {
        if (item.d === -2) continue; // import.meta
        if (!item.n) throw Error(`Computed module import prevents safe pruning: ${path}`);
        if (item.n.startsWith('.') || item.n.startsWith('/dist/')) queue.push(local(item.n, path));
      }
    } else if (path.endsWith('.css')) {
      for (const item of source.matchAll(/(?:url\(\s*|@import\s*)["']?(\/dist\/[^"')\s]+|\.[^"')\s]+)["']?/g)) {
        queue.push(local(item[1], path));
      }
    }
  }
  // Resolve the entire current graph before deleting anything. Unrelated files
  // are preserved; only esbuild-style hashed outputs and their variants qualify.
  const removed = [];
  let bytes = 0;
  for (const item of await readdir(root, { recursive: true, withFileTypes: true })) {
    if (!item.isFile() || !/-[A-Z0-9]{8}\.(?:js|css)(?:\.(?:br|gz|map))?$/.test(item.name)) continue;
    const path = resolve(item.parentPath, item.name);
    const name = relative(root, path).split(sep).join('/');
    if (current.has(name.replace(/\.(?:br|gz|map)$/, ''))) continue;
    bytes += (await stat(path)).size;
    removed.push(name);
  }
  if (write) for (const name of removed) await unlink(resolve(root, name));
  return { write, reachableAssets: current.size, removedFiles: removed.length, removedBytes: bytes, removed };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const arguments_ = process.argv.slice(2);
  if (arguments_.some(value => !['--write', '--dry-run'].includes(value)) || arguments_.length > 1) {
    throw Error('Usage: node scripts/prune_dist.mjs [--dry-run|--write]');
  }
  const result = await pruneDist(fileURLToPath(new URL('../web/dist', import.meta.url)), { write: arguments_.includes('--write') });
  console.log(JSON.stringify(result, null, 2));
}
