// @vitest-environment node
import { afterEach, describe, expect, it } from 'vitest';
import { cp, mkdtemp, mkdir, readFile, readdir, symlink, writeFile, rm } from 'node:fs/promises';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { publishBuild } from './build-output.mjs';
import { pruneDist } from '../scripts/prune_dist.mjs';

const roots = [];
afterEach(async () => { await Promise.all(roots.splice(0).map((root) => rm(root, { recursive: true, force: true }))); });
async function fixture() {
  const root = await mkdtemp(join(tmpdir(), 'pez-build-test-'));
  roots.push(root);
  const dist = join(root, 'dist'), stage = join(root, 'stage');
  await mkdir(dist);
  await mkdir(join(stage, 'chunks'), { recursive: true });
  await writeFile(join(dist, 'index.html'), 'old shell');
  await writeFile(join(dist, 'old-HASH.js'), 'old lazy entry');
  return { dist, stage };
}

describe('staged frontend publication', () => {
  it('a real compilation error preserves the served build and removes staging files', async () => {
    const { dist, stage } = await fixture();
    const webRoot = join(stage, '..');
    await mkdir(join(webRoot, 'src'));
    await writeFile(join(webRoot, 'src/main.js'), 'const broken = ;');
    await cp(fileURLToPath(new URL('./build.mjs', import.meta.url)), join(webRoot, 'build.mjs'));
    await cp(fileURLToPath(new URL('./build-output.mjs', import.meta.url)), join(webRoot, 'build-output.mjs'));
    await cp(fileURLToPath(new URL('./indicator-worker-build.mjs', import.meta.url)), join(webRoot, 'indicator-worker-build.mjs'));
    await cp(fileURLToPath(new URL('./lightweight-charts-build.mjs', import.meta.url)), join(webRoot, 'lightweight-charts-build.mjs'));
    await symlink(fileURLToPath(new URL('./node_modules', import.meta.url)), join(webRoot, 'node_modules'));
    await expect(promisify(execFile)(process.execPath, [join(webRoot, 'build.mjs')])).rejects.toMatchObject({
      code: 1,
      stderr: expect.stringContaining('Unexpected ";"'),
    });
    expect(await readFile(join(dist, 'index.html'), 'utf8')).toBe('old shell');
    expect(await readFile(join(dist, 'old-HASH.js'), 'utf8')).toBe('old lazy entry');
    expect((await readdir(webRoot)).filter((name) => name.startsWith('.dist-build-'))).toEqual([]);
  });

  it('preserves the served shell and assets when the replacement is incomplete', async () => {
    const { dist, stage } = await fixture();
    await writeFile(join(stage, 'new-HASH.js'), 'new entry');
    await expect(publishBuild(stage, dist)).rejects.toThrow('staged index.html');
    expect(await readFile(join(dist, 'index.html'), 'utf8')).toBe('old shell');
    expect(await readFile(join(dist, 'old-HASH.js'), 'utf8')).toBe('old lazy entry');
  });

  it('publishes current compression copies while retaining raw open-page assets', async () => {
    const { dist, stage } = await fixture();
    await Promise.all([
      writeFile(join(dist, 'old-HASH.js.br'), 'old brotli'),
      writeFile(join(dist, 'old-HASH.js.gz'), 'old gzip'),
      writeFile(join(dist, 'old-HASH.css'), 'old stylesheet'),
      writeFile(join(dist, 'old-HASH.css.br'), 'old stylesheet brotli'),
      writeFile(join(dist, 'old-HASH.css.gz'), 'old stylesheet gzip'),
      writeFile(join(dist, 'shared-HASH.js'), 'shared asset'),
      writeFile(join(dist, 'shared-HASH.js.br'), 'old shared compression'),
      writeFile(join(dist, 'payload.json.gz'), 'unrelated gzip'),
      writeFile(join(stage, 'new-HASH.js'), 'new entry'),
      writeFile(join(stage, 'new-HASH.js.gz'), 'new gzip'),
      writeFile(join(stage, 'shared-HASH.js'), 'shared asset'),
      writeFile(join(stage, 'shared-HASH.js.br'), 'new shared compression'),
      writeFile(join(stage, 'chunks', 'lazy-HASH.js'), 'new lazy chunk'),
      writeFile(join(stage, 'index.html'), 'new shell'),
      writeFile(join(stage, 'index.html.br'), 'compressed shell'),
    ]);
    await publishBuild(stage, dist);
    expect(await readFile(join(dist, 'index.html'), 'utf8')).toBe('new shell');
    expect(await readFile(join(dist, 'index.html.br'), 'utf8')).toBe('compressed shell');
    expect(await readFile(join(dist, 'new-HASH.js'), 'utf8')).toBe('new entry');
    expect(await readFile(join(dist, 'chunks', 'lazy-HASH.js'), 'utf8')).toBe('new lazy chunk');
    expect(await readFile(join(dist, 'old-HASH.js'), 'utf8')).toBe('old lazy entry');
    expect(await readFile(join(dist, 'old-HASH.css'), 'utf8')).toBe('old stylesheet');
    expect(await readFile(join(dist, 'new-HASH.js.gz'), 'utf8')).toBe('new gzip');
    expect(await readFile(join(dist, 'shared-HASH.js.br'), 'utf8')).toBe('new shared compression');
    expect(await readFile(join(dist, 'payload.json.gz'), 'utf8')).toBe('unrelated gzip');
    for (const asset of ['old-HASH.js', 'old-HASH.css']) {
      for (const encoding of ['br', 'gz']) {
        await expect(readFile(join(dist, `${asset}.${encoding}`))).rejects.toMatchObject({ code: 'ENOENT' });
      }
    }
  });

  it('keeps the old shell when asset publication fails', async () => {
    const { dist, stage } = await fixture();
    // A destination directory prevents atomic file replacement.
    await mkdir(join(dist, 'broken-HASH.js'));
    await writeFile(join(stage, 'broken-HASH.js'), 'new entry');
    await writeFile(join(stage, 'index.html'), 'new shell');
    await writeFile(join(stage, 'index.html.br'), 'new compressed shell');
    await expect(publishBuild(stage, dist)).rejects.toThrow();
    expect(await readFile(join(dist, 'index.html'), 'utf8')).toBe('old shell');
    await expect(readFile(join(dist, 'index.html.br'))).rejects.toThrow();
  });
});

describe('explicit old-build pruning', () => {
  async function graph() {
    const { dist } = await fixture();
    await mkdir(join(dist, 'chunks'));
    await writeFile(join(dist, 'index.html'), '<script type="module" src="/dist/main-BBBBBBBB.js"></script>');
    await writeFile(join(dist, 'main-BBBBBBBB.js'), 'export const load = () => import("./chunks/lazy-CCCCCCCC.js");');
    await writeFile(join(dist, 'chunks/lazy-CCCCCCCC.js'), 'export const value = 1;');
    await writeFile(join(dist, 'chunks/lazy-CCCCCCCC.js.br'), 'current compressed asset');
    await writeFile(join(dist, 'old-AAAAAAAA.js'), 'retired asset');
    await writeFile(join(dist, 'old-AAAAAAAA.js.gz'), 'retired gzip');
    return dist;
  }

  it('resolves lazy imports, defaults to dry run, and removes only old hashed assets', async () => {
    const dist = await graph();
    expect((await pruneDist(dist)).removedFiles).toBe(2);
    expect(await readFile(join(dist, 'old-AAAAAAAA.js'), 'utf8')).toBe('retired asset');
    expect((await pruneDist(dist, { write: true })).removedFiles).toBe(2);
    for (const name of ['main-BBBBBBBB.js', 'chunks/lazy-CCCCCCCC.js', 'chunks/lazy-CCCCCCCC.js.br', 'old-HASH.js']) {
      expect(await readFile(join(dist, name), 'utf8')).toBeTruthy();
    }
    await expect(readFile(join(dist, 'old-AAAAAAAA.js'))).rejects.toMatchObject({ code: 'ENOENT' });
    expect((await pruneDist(dist, { write: true })).removedFiles).toBe(0);
  });

  it.each(['./chunks/missing-DDDDDDDD.js', '../../outside.js'])('preserves old files when a current import cannot resolve: %s', async name => {
    const dist = await graph();
    await writeFile(join(dist, 'main-BBBBBBBB.js'), `import ${JSON.stringify(name)};`);
    await expect(pruneDist(dist, { write: true })).rejects.toThrow();
    expect(await readFile(join(dist, 'old-AAAAAAAA.js'), 'utf8')).toBe('retired asset');
  });

  it('rejects computed imports before pruning', async () => {
    const dist = await graph();
    await writeFile(join(dist, 'main-BBBBBBBB.js'), 'export const load = name => import(name);');
    await expect(pruneDist(dist, { write: true })).rejects.toThrow('Computed module import');
    expect(await readFile(join(dist, 'old-AAAAAAAA.js'), 'utf8')).toBe('retired asset');
  });
});
