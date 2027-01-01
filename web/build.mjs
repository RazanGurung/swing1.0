// Offline production bundler for the web frontend.
//
// Bundles src/main.js (and its ~150-module graph) into a small set of hashed,
// cacheable files under web/dist, then writes dist/index.html pointing at the
// hashed entry bundle. esbuild is resolved from the vendored node_modules, so
// this never touches the network (matches the GitHub-free / vendor-only build
// stance — see docs/DEPENDENCIES.md).
//
// Run from the web/ directory: `node build.mjs` (or `npm run build`).

import { rm, mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises';
import { brotliCompress, constants as zlibConstants, gzip } from 'node:zlib';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { dirname, join, relative } from 'node:path';
import * as esbuild from 'esbuild';
import { publishBuild } from './build-output.mjs';
import { indicatorWorkerBundlePlugin } from './indicator-worker-build.mjs';
import { lightweightChartsNullSafetyPlugin } from './lightweight-charts-build.mjs';

const webDir = dirname(fileURLToPath(import.meta.url));
const distDir = join(webDir, 'dist');
const brotliCompressAsync = promisify(brotliCompress);
const gzipAsync = promisify(gzip);

async function writeCompressedVariants(path) {
  const source = await readFile(path);
  const [brotli, gzipped] = await Promise.all([
    brotliCompressAsync(source, {
      params: {
        // Quality 11 makes release builds needlessly slow for almost no gain;
        // 9 is deterministic and compresses the chart bundle within ~1%.
        [zlibConstants.BROTLI_PARAM_QUALITY]: 9,
      },
    }),
    gzipAsync(source, { level: 9 }),
  ]);
  await Promise.all([
    writeFile(`${path}.br`, brotli),
    writeFile(`${path}.gz`, gzipped),
  ]);
}


async function main() {
  const stageDir = await mkdtemp(join(webDir, '.dist-build-'));
  try {

    const result = await esbuild.build({
      absWorkingDir: webDir,
      entryPoints: ['src/main.js'],
      bundle: true,
      format: 'esm',
      splitting: true,
      minify: true,
      // Production does not ship source maps — they ~double dist size and are
      // unused by the desktop single-user shell. Enable locally only if debugging.
      sourcemap: false,
      // Keep the bundle on a modern, broadly supported ESM baseline.
      target: ['es2022'],
      outdir: 'dist',
      write: false,
      entryNames: '[name]-[hash]',
      chunkNames: 'chunks/[name]-[hash]',
      metafile: true,
      logLevel: 'info',
      plugins: [lightweightChartsNullSafetyPlugin, indicatorWorkerBundlePlugin],
      // lightweight-charts is a normal ESM dependency and is bundled into the
      // production graph. This makes a successful build prove that the exact
      // pinned chart version is deployable; runtime no longer depends on a
      // separately served node_modules path.
    });

    const cssResult = await esbuild.build({
      absWorkingDir: webDir,
      entryPoints: ['styles.css'],
      bundle: true,
      minify: true,
      target: ['es2022'],
      outdir: 'dist',
      write: false,
      entryNames: 'styles-[hash]',
      metafile: true,
      logLevel: 'info',
      external: ['/assets/*'],
    });

    // Find the hashed output produced for the src/main.js entry.
    const entryOutput = Object.entries(result.metafile.outputs).find(
      ([, meta]) => meta.entryPoint === 'src/main.js',
    );
    if (!entryOutput) {
      throw new Error('build: could not locate src/main.js entry in metafile outputs');
    }
    // metafile keys are relative to web/ (e.g. "dist/main-ABCD1234.js"); the
    // server serves them at an absolute URL of the same path.
    const bundleUrl = '/' + entryOutput[0].split('\\').join('/');
    const cssOutput = Object.entries(cssResult.metafile.outputs).find(
      ([, meta]) => meta.entryPoint === 'styles.css',
    );
    if (!cssOutput) {
      throw new Error('build: could not locate styles.css output in metafile');
    }
    const cssUrl = '/' + cssOutput[0].split('\\').join('/');

    // Rewrite index.html's module script tag to point at the hashed bundle.
    // The classic /config.js script is left untouched so it still runs before
    // the deferred module bundle evaluates.
    const templatePath = join(webDir, 'index.html');
    const template = await readFile(templatePath, 'utf8');
    const moduleScriptRe = /<script\s+type="module"\s+src="\/src\/main\.js"\s*>\s*<\/script>/;
    if (!moduleScriptRe.test(template)) {
      throw new Error('build: could not find <script type="module" src="/src/main.js"> in index.html');
    }
    const shell = template.replace(
      moduleScriptRe,
      `<script type="module" src="${bundleUrl}"></script>`,
    ).replace(
      '<link rel="stylesheet" href="/styles.css">',
      `<link rel="stylesheet" href="${cssUrl}">`,
    );
    for (const output of [...result.outputFiles, ...cssResult.outputFiles]) {
      const path = join(stageDir, relative(distDir, output.path));
      await mkdir(dirname(path), { recursive: true });
      await writeFile(path, output.contents);
    }
    const indexOutput = join(stageDir, 'index.html');
    await writeFile(indexOutput, shell, 'utf8');

    const compressibleOutputs = [
      ...Object.keys(result.metafile.outputs),
      ...Object.keys(cssResult.metafile.outputs),
    ]
      .filter((output) => /\.(?:js|css)$/.test(output))
      .map((output) => join(stageDir, relative(distDir, join(webDir, output))));
    await Promise.all([...compressibleOutputs, indexOutput].map(writeCompressedVariants));
    await publishBuild(stageDir, distDir);

    console.log(`build: entry bundle ${bundleUrl}`);
    console.log(`build: stylesheet ${cssUrl}`);
    console.log(`build: wrote dist/index.html`);
  } finally {
    await rm(stageDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
