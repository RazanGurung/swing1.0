#!/usr/bin/env node
// Supplemental Lighthouse lab audit on the isolated, exact-version browser.
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { resolve, join } from 'node:path';
import assert from 'node:assert/strict';
import { ensureCdpEndpoint, resolveCdpUrl } from './lib/cdp-browser.mjs';
import { isIsolatedSmokeApp } from './lib/recovery-smoke.mjs';

const exec = promisify(execFile);
const app = new URL(process.env.PEZ_URL || 'http://127.0.0.1:5002');
assert.ok(isIsolatedSmokeApp(app), 'Lighthouse requires an isolated runtime');
assert.ok(process.env.PEZ_EXPECT_BROWSER_VERSION, 'Require the current verified Chrome version');
const toolsRoot = fileURLToPath(new URL('../.tools/devtools/', import.meta.url));
const cli = join(toolsRoot, 'node_modules/lighthouse/cli/index.js');
const out = resolve(process.env.PEZ_DIAGNOSTIC_REPORT_DIR || 'performance-results/devtools-diagnostic');
await mkdir(out, { recursive: true });
let lifecycle;
try {
  // Tool dependencies are separate from application dependencies and are refreshed.
  await exec('npm', ['install', '--prefix', toolsRoot, 'lighthouse@latest', '--ignore-scripts', '--no-fund', '--no-audit'], { timeout:120000 });
  lifecycle = await ensureCdpEndpoint(resolveCdpUrl());
  const endpoint = new URL(lifecycle.url);
  assert.ok(['127.0.0.1','localhost'].includes(endpoint.hostname), 'Use local diagnostic Chrome');
  await exec(process.execPath, [cli, app.href, `--port=${endpoint.port}`, `--hostname=${endpoint.hostname}`,
    '--preset=desktop', '--throttling-method=provided', '--only-categories=performance,accessibility,best-practices',
    '--output=json', `--output-path=${join(out,'lighthouse.json')}`, '--quiet'], { timeout:180000, maxBuffer:1048576 });
  const result = JSON.parse(await readFile(join(out,'lighthouse.json'), 'utf8'));
  if (result.runtimeError) throw Error(result.runtimeError.message);
  const summary = { status:'captured', lighthouseVersion:result.lighthouseVersion,browser:lifecycle.version,
    scores:Object.fromEntries(Object.entries(result.categories).map(([key,value])=>[key,value.score])),
    failedAudits:Object.values(result.audits).filter(a=>a.score!==null&&a.score<1).map(a=>({id:a.id,title:a.title,score:a.score,displayValue:a.displayValue})),
    qualification:'Single desktop lab navigation. Scores are diagnostic observations; they do not establish streaming latency, field INP, funded execution or complete accessibility acceptance.' };
  await writeFile(join(out,'lighthouse-summary.json'), JSON.stringify(summary,null,2)+'\n');
  console.log(JSON.stringify(summary,null,2));
} finally {await lifecycle?.cleanup();}
