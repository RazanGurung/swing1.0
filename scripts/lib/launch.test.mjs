import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, writeFile, readFile, rm } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createServer } from 'node:net';
import { parsePort, assertPortFree, ownsServer } from '../launch.mjs';

async function freePort() {
  const server = createServer();
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const port = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return port;
}

test('launcher validates ports and refuses an existing listener without stopping it', async () => {
  assert.equal(parsePort(), 5001);
  assert.equal(parsePort('5012'), 5012);
  for (const value of ['', '5001junk', '1.5', '-1', '0', '65536']) assert.throws(() => parsePort(value));
  const server = createServer();
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    await assert.rejects(assertPortFree(server.address().port), /occupied/);
    assert(server.listening);
    assert.equal(ownsServer(process.pid, '/not-this-checkout'), false);
  } finally { await new Promise(resolve => server.close(resolve)); }
});

test('shared launcher waits for readiness and drains its own child on termination in a path with spaces', { skip: process.platform === 'win32' }, async () => {
  const root = await mkdtemp(join(tmpdir(), 'pez launch fixture '));
  const port = await freePort();
  const executable = join(root, 'hyperliquid-server');
  await writeFile(executable, `#!${process.execPath}\nconst http=require('node:http');const fs=require('node:fs');let ready=false;
const server=http.createServer((req,res)=>{res.statusCode=ready?200:503;res.end('{}');});
server.listen(process.env.PORT,'127.0.0.1');setTimeout(()=>{ready=true;fs.writeFileSync('became-ready','yes');},150);
process.on('SIGTERM',()=>{fs.writeFileSync('drained','yes');server.close(()=>process.exit(0));});\n`, { mode: 0o755 });
  const moduleUrl = new URL('../launch.mjs', import.meta.url).href;
  const child = spawn(process.execPath, ['--input-type=module', '-e',
    `import {launch} from ${JSON.stringify(moduleUrl)};launch({root:${JSON.stringify(root)},build:async()=>{}}).then(code=>{process.exitCode=code}).catch(e=>{console.error(e);process.exitCode=1});`],
    { env: { ...process.env, PORT: String(port), PEZ_NO_BROWSER: '1' }, stdio: ['ignore', 'pipe', 'pipe'] });
  let output = '';
  child.stdout.on('data', data => { output += data; });
  child.stderr.on('data', data => { output += data; });
  const exit = new Promise(resolve => child.on('exit', code => resolve(code)));
  try {
    const deadline = Date.now() + 10000;
    while (!output.includes('PEZ is ready.') && Date.now() < deadline && child.exitCode === null) await new Promise(resolve => setTimeout(resolve, 30));
    assert.match(output, /PEZ is ready\./);
    assert.equal(await readFile(join(root, 'became-ready'), 'utf8'), 'yes');
    child.kill('SIGTERM');
    assert.equal(await exit, 0, output);
    assert.equal(await readFile(join(root, 'drained'), 'utf8'), 'yes');
    await assert.rejects(readFile(join(root, '.pez-server.pid')), /ENOENT/);
  } finally {
    if (child.exitCode === null) { child.kill('SIGTERM'); await exit; }
    await rm(root, { recursive: true, force: true });
  }
});

test('a failed offline Go build preserves the previous executable and removes staging', async () => {
  const { runGoTask } = await import('../go-task.mjs');
  const { mkdir, readdir } = await import('node:fs/promises');
  const root = await mkdtemp(join(tmpdir(), 'pez failed build '));
  const version = (await readFile(new URL('../../go.mod', import.meta.url), 'utf8')).match(/^go (.+)$/m)[1];
  const name = process.platform === 'win32' ? 'hyperliquid-server.exe' : 'hyperliquid-server';
  try {
    await mkdir(join(root, 'cmd/server'), { recursive: true });
    await writeFile(join(root, 'go.mod'), `module fixture\n\ngo ${version}\n`);
    await writeFile(join(root, 'cmd/server/main.go'), 'package main\nfunc main( {');
    await writeFile(join(root, name), 'previous release');
    await assert.rejects(runGoTask('build', { root }));
    assert.equal(await readFile(join(root, name), 'utf8'), 'previous release');
    assert(!(await readdir(root)).some(path => path.startsWith('.server-build-')));
  } finally { await rm(root, { recursive: true, force: true }); }
});
