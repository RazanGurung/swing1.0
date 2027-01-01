#!/usr/bin/env node
// Install the official latest Stable Chrome for Testing inside this workspace.
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { mkdir, readFile, writeFile, rename, rm, access } from 'node:fs/promises';
import { createWriteStream, createReadStream } from 'node:fs';
import { Readable, Transform } from 'node:stream';
import { createHash } from 'node:crypto';
import { pipeline } from 'node:stream/promises';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

const exec = promisify(execFile);
const root = fileURLToPath(new URL('../.tools/chrome-for-testing/', import.meta.url));
export const manifestUrl = 'https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json';
const platforms = { 'darwin-arm64': 'mac-arm64', 'darwin-x64': 'mac-x64', 'linux-x64': 'linux64', 'linux-arm64': 'linux-arm64' };

export function stableDownload(manifest, platform) {
  const stable = manifest?.channels?.Stable;
  if (!/^\d+\.\d+\.\d+\.\d+$/.test(stable?.version || '')) throw Error('Invalid Stable version manifest');
  const entry = stable.downloads?.chrome?.find(row => row.platform === platform);
  const expected = `https://storage.googleapis.com/chrome-for-testing-public/${stable.version}/${platform}/chrome-${platform}.zip`;
  if (entry?.url !== expected) throw Error('Missing or unexpected official Chrome download URL');
  return { version: stable.version, url: entry.url, platform, manifestTimestamp: manifest.timestamp };
}

export async function setupChrome({ check = false } = {}) {
  const platform = platforms[`${process.platform}-${process.arch}`];
  if (!platform) throw Error(`Unsupported platform: ${process.platform}/${process.arch}`);
  const response = await fetch(manifestUrl, { signal: AbortSignal.timeout(20000) });
  if (!response.ok) throw Error(`Chrome Stable manifest HTTP ${response.status}`);
  const stable = stableDownload(await response.json(), platform);
  const directory = join(root, stable.version);
  const binary = platform.startsWith('mac-')
    ? join(directory, `chrome-${platform}`, 'Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing')
    : join(directory, `chrome-${platform}`, 'chrome');
  let present = false;
  try { await access(binary); present = true; } catch { /* install below */ }
  let receipt;
  try { receipt = JSON.parse(await readFile(join(directory, 'download.json'), 'utf8')); } catch { /* require a verified download */ }
  present = present && receipt?.url === stable.url;
  if (!present && check) throw Error(`Latest Stable ${stable.version} is not installed. Run node scripts/setup-chrome.mjs`);
  if (!present) {
    await mkdir(root, { recursive: true });
    const archive = join(root, `chrome-${stable.version}.zip.tmp`);
    const stage = join(root, `${stable.version}.stage-${process.pid}`);
    try {
      const download = await fetch(stable.url, { signal: AbortSignal.timeout(180000) });
      if (!download.ok) throw Error(`Chrome download HTTP ${download.status}`);
      const sha = createHash('sha256'), md5 = createHash('md5');
      await pipeline(Readable.fromWeb(download.body), new Transform({transform(chunk, encoding, callback) {
        sha.update(chunk); md5.update(chunk); callback(null, chunk);
      }}), createWriteStream(archive));
      const archiveSha256 = sha.digest('hex'), archiveMd5 = md5.digest('base64');
      const expectedMd5 = /(?:^|,)\s*md5=([^,]+)/.exec(download.headers.get('x-goog-hash') || '')?.[1];
      if (expectedMd5 && expectedMd5 !== archiveMd5) throw Error('Chrome ZIP differs from official storage checksum');
      receipt = { url: stable.url, archiveSha256, archiveMd5, officialMd5Matched: Boolean(expectedMd5), downloadedAt: new Date().toISOString() };
      await mkdir(stage, { recursive: true });
      await exec('unzip', ['-q', archive, '-d', stage], { timeout: 120000 });
      await writeFile(join(stage, 'download.json'), JSON.stringify(receipt, null, 2) + '\n');
      if (await access(directory).then(() => true, () => false)) await rename(directory, `${directory}.previous-${Date.now()}`);
      await rename(stage, directory);
    } finally {
      await rm(archive, { force: true });
      await rm(stage, { force: true, recursive: true });
    }
  }
  const { stdout } = await exec(binary, ['--version'], { timeout: 15000 });
  if (!stdout.includes(` ${stable.version}`)) throw Error(`Installed binary version differs: ${stdout.trim()}`);
  let signature = 'not applicable';
  if (process.platform === 'darwin') {
    const bundle = join(directory, `chrome-${platform}`, 'Google Chrome for Testing.app');
    try { await exec('codesign', ['--verify', '--deep', '--strict', bundle], { timeout: 30000 }); signature = 'verified'; }
    catch(error) {
      const detail = await exec('codesign', ['-dv', '--verbose=2', bundle], { timeout: 15000 });
      if (!detail.stderr.includes('Signature=adhoc') || !detail.stderr.includes('Sealed Resources=none')) throw error;
      signature = 'official testing distribution has an ad-hoc linker signature and no sealed resource envelope; not Apple identity verified';
    }
  }
  const binarySha = createHash('sha256');
  for await (const chunk of createReadStream(binary)) binarySha.update(chunk);
  const installed = { ...stable, binary, checkedAt: new Date().toISOString(), source: manifestUrl,
    download: receipt, binarySha256: binarySha.digest('hex'), signature };
  await mkdir(root, { recursive: true });
  const temporary = join(root, `current.json.tmp-${process.pid}`);
  await writeFile(temporary, JSON.stringify(installed, null, 2) + '\n');
  await rename(temporary, join(root, 'current.json'));
  return installed;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  if (process.argv.slice(2).some(arg => arg !== '--check')) throw Error('Usage: node scripts/setup-chrome.mjs [--check]');
  setupChrome({ check: process.argv.includes('--check') }).then(result => console.log(JSON.stringify(result, null, 2)))
    .catch(error => { console.error(`Chrome freshness not verified: ${error.cause?.message || error.message}`); process.exitCode = 1; });
}
