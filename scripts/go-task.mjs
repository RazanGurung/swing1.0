#!/usr/bin/env node
// One offline Go toolchain/cache policy for Make and both desktop launchers.
import { execFileSync } from 'node:child_process';
import { mkdtemp, mkdir, readFile, writeFile, rename, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');

export async function runGoTask(task, { root = projectRoot, env = process.env, args = [] } = {}) {
  if (!['build', 'test', 'vet'].includes(task)) throw Error(`Unknown Go task: ${task}`);
  const toolchain = execFileSync('go', ['env', 'GOROOT'], { cwd: root, env, encoding: 'utf8' }).trim();
  const go = join(toolchain, 'bin', process.platform === 'win32' ? 'go.exe' : 'go');
  const retained = env.PEZ_GO_CACHE;
  const cache = retained
    ? resolve(root, retained === 'shared' ? '.cache/gocache' : retained)
    : await mkdtemp(join(tmpdir(), 'pez-go-cache-'));
  await mkdir(cache, { recursive: true });
  const offline = { ...env, GOROOT: toolchain, GOTOOLCHAIN: 'local', GOCACHE: cache,
    GOFLAGS: '-mod=vendor', GOPROXY: 'off', GOSUMDB: 'off' };
  let stage;
  try {
    if (task !== 'build') {
      execFileSync(go, [task, ...args, './...', ...(task === 'test' ? ['-count=1'] : [])], { cwd: root, env: offline, stdio: 'inherit' });
      return;
    }
    stage = await mkdtemp(join(root, '.server-build-'));
    const name = process.platform === 'win32' ? 'hyperliquid-server.exe' : 'hyperliquid-server';
    const output = join(stage, name);
    execFileSync(go, ['build', '-trimpath', '-ldflags=-s -w', `-asmflags=all=-trimpath=${root}`, '-o', output, './cmd/server'],
      { cwd: root, env: offline, stdio: 'inherit' });
    // Match the release's equal-length source-path scrubbing before signing.
    const binary = await readFile(output), pattern = Buffer.from(root), replacement = Buffer.alloc(pattern.length, 46);
    for (let at = binary.indexOf(pattern); at !== -1; at = binary.indexOf(pattern, at + pattern.length)) replacement.copy(binary, at);
    await writeFile(output, binary);
    if (process.platform === 'darwin') execFileSync('codesign', ['--force', '--sign', '-', output], { stdio: 'inherit' });
    await rename(output, join(root, name));
  } finally {
    if (stage) await rm(stage, { recursive: true, force: true });
    if (!retained) await rm(cache, { recursive: true, force: true });
  }
}

export async function buildRelease(options = {}) {
  const { root = projectRoot, env = process.env } = options;
  execFileSync(process.platform === 'win32' ? 'npm.cmd' : 'npm', ['--prefix', 'web', 'run', 'build'],
    { cwd: root, env, stdio: 'inherit', shell: process.platform === 'win32' });
  await runGoTask('build', { root, env });
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  runGoTask(process.argv[2], { args: process.argv.slice(3) }).catch(error => {
    console.error(error.message); process.exitCode = error.status || 1;
  });
}
