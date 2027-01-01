#!/usr/bin/env node
// Uses only the runner's isolated backend. Capture verifies real accumulation;
// restart verifies durable recovery and archive/reset against the same runtime.
import { readFile, writeFile, readdir } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { gunzipSync } from 'node:zlib';
const app = new URL(process.env.PEZ_URL || '');
const directory = process.env.PEZ_PROFILE_SMOKE_DIR;
const baselinePath = process.env.PEZ_PROFILE_SMOKE_BASELINE;
if (!['127.0.0.1', 'localhost'].includes(app.hostname) || app.port === '5001' || !directory || !baselinePath
  || !resolve(directory).includes('pez-live-smoke.')) throw new Error('Profile smoke requires the isolated live-smoke runtime.');
const phase = process.argv[2];
const observations = [];
function check(value, label, detail) {
  observations.push({ label, passed: !!value, detail });
  if (!value) throw new Error(`${label}: ${JSON.stringify(detail)}`);
}
async function get(coin) {
  const response = await fetch(new URL(`/api/dom-profile?coin=${encodeURIComponent(coin)}`, app), { signal: AbortSignal.timeout(10000) });
  if (!response.ok) throw new Error(`Profile GET ${coin}: ${response.status}`);
  return response.json();
}
function conserved(profile) {
  let buy=0, sell=0, count=0;
  for (const level of profile.levels) { buy+=level.buyVol; sell+=level.sellVol; count+=level.count; }
  const near=(a,b)=>Math.abs(a-b)<=Math.max(1,Math.abs(b))*1e-9;
  return near(buy,profile.buyVol) && near(sell,profile.sellVol) && count===profile.count && profile.levelCount===profile.levels.length;
}
async function diskProfiles() {
  const files = (await readdir(directory)).filter(name=>name.endsWith('.json.gz'));
  const result=[];
  for (const file of files) result.push(JSON.parse(gunzipSync(await readFile(join(directory,file)))));
  return result;
}
try {
 if (phase === 'capture') {
  const before=Object.fromEntries(await Promise.all(['BTC','NEAR'].map(async coin=>[coin,await get(coin)])));
  for (const [coin,p] of Object.entries(before)) {
   check(p.count>0 && p.buyVol+p.sellVol>0,`${coin} real executed volume exists`,{count:p.count,levels:p.levelCount,status:p.status});
   check(conserved(p),`${coin} buy/sell and print totals equal exact-price aggregates`,{buy:p.buyVol,sell:p.sellVol,count:p.count});
  }
  await new Promise(resolve=>setTimeout(resolve,7000));
  const after=Object.fromEntries(await Promise.all(['BTC','NEAR'].map(async coin=>[coin,await get(coin)])));
  for (const [coin,p] of Object.entries(after)) {
   check(p.profileId===before[coin].profileId && p.count>=before[coin].count && conserved(p),`${coin} repeated reads preserve monotonically accumulated totals`,{before:before[coin].count,after:p.count});
  }
  // At least the selected market must advance while the book test's browser has closed.
  check(Object.keys(after).some(coin=>after[coin].count>before[coin].count),'collector continues after the browser closes',Object.fromEntries(Object.keys(after).map(coin=>[coin,{before:before[coin].count,after:after[coin].count}])));
  const disk=await diskProfiles();
  for (const coin of ['BTC','NEAR']) {
   const saved=disk.find(p=>p.meta.coin===coin);
   check(saved?.meta.profileId===after[coin].profileId && saved.meta.count>0,`${coin} atomic checkpoint contains observed history`,saved?.meta);
  }
  const policyResponse=await fetch(new URL('/api/dom-profile/reset-policy',app));
  const policy=await policyResponse.json();
  check(policyResponse.ok && policy.mode==='weekly' && policy.timezone==='UTC','global reset mode is weekly UTC before persistence test',policy);
  const change=await fetch(new URL('/api/dom-profile/reset-policy',app),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode:'daily',revision:policy.revision})});
  const changed=await change.json();
  check(change.ok && changed.mode==='daily','global reset option changes without resetting existing sessions',changed);
  for(const coin of ['BTC','NEAR']) {
   const current=await get(coin);
   check(current.resetPolicy.mode==='daily' && current.profileId===after[coin].profileId && current.count>=after[coin].count,`${coin} shares global mode and retains history`,current.resetPolicy);
   after[coin]=current;
  }
  await writeFile(baselinePath,JSON.stringify(after,null,2)+'\n');
 } else if (phase === 'restart') {
  const before=JSON.parse(await readFile(baselinePath,'utf8'));
  const deadline=Date.now()+60000;
  let profiles;
  do {
   profiles=Object.fromEntries(await Promise.all(['BTC','NEAR'].map(async coin=>[coin,await get(coin)])));
   if (Object.values(profiles).every(p=>p.status==='LIVE'||p.status==='GAPS'||p.status==='PAUSED')) break;
   await new Promise(resolve=>setTimeout(resolve,1000));
  } while(Date.now()<deadline);
  for (const [coin,p] of Object.entries(profiles)) {
   check(p.resetPolicy.mode===before[coin].resetPolicy.mode && p.resetPolicy.revision===before[coin].resetPolicy.revision && p.resetPolicy.timezone==='UTC',`${coin} global reset schedule survives server restart`,p.resetPolicy);
   check(p.profileId===before[coin].profileId && p.count>=before[coin].count && conserved(p),`${coin} server restart restores totals and profile identity`,{before:before[coin].count,after:p.count,status:p.status});
   check(p.status==='PAUSED' || p.gaps.length>before[coin].gaps.length,`${coin} restart interval is explicitly unverified`,p.gaps);
  }
  const old=profiles.NEAR;
  const reset=await fetch(new URL('/api/dom-profile/reset',app),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({coin:'NEAR',profileId:old.profileId})});
  const next=await reset.json();
  check(reset.ok && next.profileId!==old.profileId && next.generation===old.generation+1 && next.count===0,'explicit reset creates an empty new generation',next);
  const archived=JSON.parse(gunzipSync(await readFile(join(directory,'archive',old.profileId+'.json.gz'))));
  check(archived.meta.profileId===old.profileId && archived.meta.count>=old.count,'reset archives all previous observed volume',archived.meta);
  const stale=await fetch(new URL('/api/dom-profile/reset',app),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({coin:'NEAR',profileId:old.profileId})});
  check(stale.status===409,'late reset cannot overwrite the new profile',stale.status);
  const policy=next.resetPolicy;
  const restore=await fetch(new URL('/api/dom-profile/reset-policy',app),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode:'weekly',revision:policy.revision})});
  check(restore.ok && (await restore.json()).mode==='weekly','restored the default universal weekly mode');
 } else throw new Error('Expected capture or restart phase');
 console.log(JSON.stringify({status:'passed',phase,checks:observations.length,observations},null,2));
} catch(error) {
 console.log(JSON.stringify({status:'failed',phase,checks:observations.length,observations,error:error.message},null,2));process.exitCode=1;
}
