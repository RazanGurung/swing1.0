#!/usr/bin/env node
// Shared desktop startup. Refuse foreign listeners; stop only a proven owner.
import { spawn, execFileSync } from 'node:child_process';
import { readFile, writeFile, unlink } from 'node:fs/promises';
import { createServer } from 'node:net';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildRelease, projectRoot } from './go-task.mjs';

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
export function parsePort(value = '5001') {
  if (!/^\d+$/.test(String(value)) || Number(value) < 1 || Number(value) > 65535) throw Error('PORT must be between 1 and 65535');
  return Number(value);
}
export function processIsAlive(pid) {
  try { process.kill(pid, 0); return true; } catch { return false; }
}
export function ownsServer(pid, root) {
  if (!Number.isSafeInteger(pid) || pid <= 0 || !processIsAlive(pid)) return false;
  const binary = join(root, process.platform === 'win32' ? 'hyperliquid-server.exe' : 'hyperliquid-server');
  try {
    if (process.platform === 'win32') {
      const exe = execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command',
        `(Get-CimInstance Win32_Process -Filter 'ProcessId = ${pid}').ExecutablePath`], { encoding: 'utf8', windowsHide: true }).trim();
      return exe.toLowerCase() === binary.toLowerCase();
    }
    const command = execFileSync('ps', ['-p', String(pid), '-o', 'command='], { encoding: 'utf8' }).trim();
    const cwd = process.platform === 'darwin'
      ? execFileSync('lsof', ['-a', '-p', String(pid), '-d', 'cwd', '-Fn'], { encoding: 'utf8' }).split('\n').find(line => line.startsWith('n'))?.slice(1)
      : execFileSync('readlink', [`/proc/${pid}/cwd`], { encoding: 'utf8' }).trim();
    return cwd === root && (command === binary || command === './hyperliquid-server');
  } catch { return false; }
}
export async function assertPortFree(port) {
  const server = createServer();
  await new Promise((resolve, reject) => {
    server.once('error', () => reject(Error(`Port ${port} is occupied; stop its owner or choose another PORT.`)));
    server.listen(port, '127.0.0.1', () => server.close(resolve));
  });
}

export async function launch({ root = projectRoot, env = process.env, build = buildRelease } = {}) {
  root = resolve(root);
  const port = parsePort(env.PORT), pidFile = join(root, '.pez-server.pid');
  let recorded;
  try { recorded = Number((await readFile(pidFile, 'utf8')).trim()); } catch {}
  if (ownsServer(recorded, root)) {
    // Windows has no POSIX SIGTERM delivery to a separate Go console process.
    // Let Ctrl+C reach that process rather than using TerminateProcess/taskkill.
    if (process.platform === 'win32') throw Error('PEZ is already running. Stop its launcher with Ctrl+C before restarting.');
    process.kill(recorded, 'SIGTERM');
    const deadline = Date.now() + 15000;
    while (processIsAlive(recorded) && Date.now() < deadline) await sleep(100);
    if (processIsAlive(recorded)) throw Error('Previous PEZ is still saving data; wait for it to stop before restarting.');
  }
  await assertPortFree(port);
  console.log('Building the frontend and server...');
  await build({ root, env });
  await assertPortFree(port);
  const child = spawn(join(root, process.platform === 'win32' ? 'hyperliquid-server.exe' : 'hyperliquid-server'), [],
    { cwd: root, env: { ...env, PORT: String(port) }, stdio: 'inherit' });
  let exited = false;
  const completion = new Promise((resolve, reject) => {
    child.once('error', error => { exited = true; reject(error); });
    child.once('exit', code => { exited = true; resolve(code ?? 1); });
  });
  // Observe spawn errors immediately, including while readiness is polling.
  completion.catch(() => {});
  const stop = () => {
    if (!exited && process.platform !== 'win32') child.kill('SIGTERM');
  };
  const signals = process.platform === 'win32' ? ['SIGINT', 'SIGBREAK'] : ['SIGINT', 'SIGTERM', 'SIGHUP'];
  for (const signal of signals) process.on(signal, stop);
  try {
    if (!child.pid) return await completion;
    await writeFile(pidFile, `${child.pid}\n`);
    console.log(`Waiting for full chart readiness at http://127.0.0.1:${port}/readyz`);
    while (!exited) {
      const ready = await fetch(`http://127.0.0.1:${port}/readyz`, { signal: AbortSignal.timeout(2000) }).catch(() => null);
      if (ready?.ok && !exited) break;
      await sleep(500);
    }
    if (exited) { const code = await completion; throw Error(`Server exited during startup (${code})`); }
    const url = `http://127.0.0.1:${port}`;
    if (env.PEZ_NO_BROWSER !== '1') {
      if (process.platform === 'darwin') execFileSync('open', [url]);
      else if (process.platform === 'win32') execFileSync('cmd.exe', ['/d', '/c', 'start', '', url]);
      else execFileSync('xdg-open', [url]);
    }
    console.log('PEZ is ready. Keep this window open; press Ctrl+C to stop.');
    return await completion;
  } finally {
    stop();
    if (!exited) await completion.catch(() => {});
    for (const signal of signals) process.off(signal, stop);
    if ((await readFile(pidFile, 'utf8').catch(() => '')).trim() === String(child.pid)) await unlink(pidFile).catch(() => {});
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  launch().then(code => { process.exitCode = code; }).catch(error => { console.error(error.message); process.exitCode = 1; });
}
