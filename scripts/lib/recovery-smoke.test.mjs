import assert from 'node:assert/strict';
import { test } from 'node:test';
import { RECOVERY_GATE_NAMES, recoverySmokeStatus, isIsolatedSmokeApp, isBlockedMutation, candleRegressed } from './recovery-smoke.mjs';
test('a live smoke cannot pass with omitted, duplicate, failed gates or late runtime errors',()=>{
 const gates=RECOVERY_GATE_NAMES.map(name=>({name,status:'passed'}));
 assert.equal(recoverySmokeStatus(gates),'passed');
 assert.equal(recoverySmokeStatus(gates.slice(1)),'failed');
 assert.equal(recoverySmokeStatus([...gates.slice(1),gates[1]]),'failed');
 assert.equal(recoverySmokeStatus(gates,[{type:'runtime'}]),'failed');
 assert.equal(recoverySmokeStatus(gates.map((g,i)=>i===0?{...g,status:'failed'}:g)),'failed');
});
test('live smoke excludes production, remote, and implicit-port instances',()=>{
 for(const url of ['http://127.0.0.1:5001','http://127.0.0.1','https://example.com:5002','http://user:password@localhost:5002']) assert.equal(isIsolatedSmokeApp(new URL(url)),false,url);
 for(const url of ['http://127.0.0.1:5002','http://localhost:5003','http://[::1]:5004']) assert.equal(isIsolatedSmokeApp(new URL(url)),true,url);
});
test('mutation interception preserves GET reads and safe prefixed routes',()=>{
 const policy=[{route:'/api/color-palette-templates',method:'PUT',auditIntercept:true},{route:'/api/order',method:'POST',auditIntercept:true}];
 const req=(method,path)=>({method,url:`http://127.0.0.1:5002${path}`});
 assert.equal(isBlockedMutation(req('GET','/api/color-palette-templates'),policy),false);
 assert.equal(isBlockedMutation(req('PUT','/api/color-palette-templates?x=1'),policy),true);
 assert.equal(isBlockedMutation(req('POST','/api/order-preview'),policy),false);
 assert.equal(isBlockedMutation(req('POST','/api/order'),policy),true);
});
test('live candle checks normalize timestamps and allow counters to reset in a new bucket',()=>{
 const original={t:1791244500,n:20,v:'20',cvdDelta:14};
 assert.equal(candleRegressed(original,{t:1791244500000,n:20,v:'20',cvdDelta:-10}),false);
 assert.equal(candleRegressed(original,{t:1791244500,n:6,v:'6'}),true);
 assert.equal(candleRegressed(original,{t:1791244560,n:1,v:'1'}),false);
 assert.equal(candleRegressed(original,{t:1791244440,n:30,v:'30'}),true);
 assert.equal(candleRegressed(original,null),true);
 assert.equal(candleRegressed(original,{t:1791244500}),true);
});
