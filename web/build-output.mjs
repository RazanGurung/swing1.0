import { mkdir, readdir, rename, unlink } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';

// Publish immutable assets first, then atomically switch the HTML entry point.
// Keep previous hashed assets so an already open page can still lazy-load them.
// Only the current build keeps compression copies; old assets fall back to raw.
// Compilation/compression happen entirely in a staging directory.
export async function publishBuild(stageDir, distDir) {
  await mkdir(distDir, { recursive: true });
  const entries = await readdir(stageDir, { recursive: true, withFileTypes: true });
  const files = entries.filter((entry) => entry.isFile()).map((entry) => ({
    source: join(entry.parentPath, entry.name),
    relative: relative(stageDir, join(entry.parentPath, entry.name)),
  }));
  const shell = files.find((file) => file.relative === 'index.html');
  if (!shell) throw new Error('build: staged index.html is missing');
  // Compression variants can switch separately: either HTML version refers
  // only to assets that already exist. Switch plain HTML last.
  const shellVariants = files.filter((file) => /^index\.html\.(br|gz)$/.test(file.relative));
  const assets = files.filter((file) => file !== shell && !shellVariants.includes(file));
  for (const file of [...assets, ...shellVariants]) {
    const destination = join(distDir, file.relative);
    await mkdir(dirname(destination), { recursive: true });
    await rename(file.source, destination);
  }
  const published = new Set(assets.map((file) => file.relative));
  const retained = await readdir(distDir, { recursive: true, withFileTypes: true });
  for (const entry of retained) {
    if (!entry.isFile() || !/\.(?:js|css)\.(?:br|gz)$/.test(entry.name)) continue;
    const path = join(entry.parentPath, entry.name);
    if (!published.has(relative(distDir, path))) await unlink(path);
  }
  await rename(shell.source, join(distDir, 'index.html'));
}
