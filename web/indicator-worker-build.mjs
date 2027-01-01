import { build } from 'esbuild';
import { fileURLToPath } from 'node:url';

export const indicatorWorkerBundlePlugin = {
  name: 'indicator-worker-bundle',
  setup(bundler) {
    bundler.onLoad({ filter: /compiled-indicator-worker\.js$/ }, async () => {
      const { outputFiles } = await build({
        entryPoints: [fileURLToPath(new URL('./src/chart/indicator-worker-entry.js', import.meta.url))],
        bundle: true, minify: true, format: 'iife', target: ['es2022'], write: false,
      });
      return {
        contents: `export const COMPILED_INDICATOR_WORKER_SCRIPT = ${JSON.stringify(outputFiles[0].text)};`,
        loader: 'js',
      };
    });
  },
};
