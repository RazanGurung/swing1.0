'use strict';
const fs=require('node:fs');
const venues={hyperliquid:'wss://api.hyperliquid.xyz/ws',bybit:'wss://stream.bybit.com/v5/public/linear'};
const feeds={
 jev:['http://192.168.1.97:5001/api/news?coins=BTC,ETH',10],
 fed:['https://www.federalreserve.gov/feeds/press_monetary.xml',30],
 calendar:['https://www.bls.gov/schedule/news_release/bls.ics',360],
 cpi:['https://www.bls.gov/feed/cpi.rss',30],
 empsit:['https://www.bls.gov/feed/empsit.rss',30],
 ppi:['https://www.bls.gov/feed/ppi.rss',30]
};
for(const s of ['CUSR0000SA0','CES0000000001','LNS14000000'])
 feeds['series_'+s]=['https://api.bls.gov/publicAPI/v2/timeseries/data/'+s,360];
const dir='state/',file=dir+'events.db';
const size=p=>fs.existsSync(p)?fs.statSync(p).size:0;
function capacity(){
 const f=fs.statfsSync(dir),bytes=size(file)+size(file+'-wal');
 if(bytes>=36*2**30||f.bavail*f.bsize<30*2**30)throw Error('storage guard');
 return bytes;
}
function save(x){
 fs.writeFileSync(dir+'health.tmp',JSON.stringify(x,null,2));fs.renameSync(dir+'health.tmp',dir+'health.json');
}
exports.run=function(archive){
 capacity();
 const a=archive(file),db=a.db,links={},started=Date.now(),sockets=new Set();
 let queue=[],bad=0,stopping=false;
 a.event('service','start');
 const getPoll=db.prepare('SELECT * FROM polls WHERE feed=?');
 const mark=db.prepare('INSERT INTO polls(feed,attempt) VALUES(?,?) ON CONFLICT(feed) DO UPDATE SET attempt=excluded.attempt');
 const ok=db.prepare('UPDATE polls SET success=?,error=NULL WHERE feed=?');
 const failed=db.prepare('UPDATE polls SET error=? WHERE feed=?');
 async function poll(){
   for(const [k,[url,minutes]] of Object.entries(feeds)){
     if(stopping)return;
     const old=getPoll.get(k);
     if(old&&Date.now()-old.attempt<minutes*60000)continue;
     mark.run(k,Date.now());
     try{
       const r=await fetch(url,{redirect:'error',signal:AbortSignal.timeout(12000)});
       if(!r.ok){await r.body?.cancel();throw Error('HTTP '+r.status)}
       const parts=[];let len=0;
       for await(const bytes of r.body){len+=bytes.length;if(len>3000000)throw Error('feed too large');parts.push(bytes)}
       const raw=Buffer.concat(parts).toString(),seen=Date.now();
       a.transaction(()=>{a.release(k,raw,seen);ok.run(seen,k)});
     }catch(e){failed.run(e.message.slice(0,120),k);a.event(k,'failure',e.message)}
   }
   setTimeout(poll,60000);
 }
 function flush(){
   if(!queue.length)return;
   a.transaction(()=>{for(const [name,x,seen,initial] of queue){
     try{a.accept(name,x,seen,initial)}catch(e){
       if(e.code?.startsWith('ERR_SQLITE'))throw e;
       bad++;if(bad<=10||bad%100===0)a.event(name,'rejected',e.message);
     }
   }});
   queue=[];
 }
 function connect(name,attempt=0){
   if(stopping)return;
   const hl=name==='hyperliquid',w=new WebSocket(venues[name]),initial=new Set(),open=Date.now();
   sockets.add(w);
   const info=links[name]={connected:false,attempt,since:open,lastFrame:null,subscriptions:0};
   const send=x=>w.send(JSON.stringify(x));
   w.onopen=()=>{
     info.connected=true;a.event(name,'connected');
     if(hl)for(const type of ['trades','l2Book'])for(const coin of ['BTC','ETH'])send({method:'subscribe',subscription:{type,coin}});
     else send({op:'subscribe',args:['allLiquidation.BTCUSDT','allLiquidation.ETHUSDT']});
   };
   w.onmessage=e=>{
     const seen=Date.now(); info.lastFrame=seen;
     let x;try{x=JSON.parse(e.data)}catch{bad++;return}
     if(x.channel==='subscriptionResponse'){info.subscriptions++;return}
     if(x.op==='subscribe'&&x.success){info.subscriptions=2;return}
     if(x.success===false||x.channel==='error'){a.event(name,'subscription_error');w.close();return}
     if(!['trades','l2Book'].includes(x.channel)&&!x.topic?.startsWith('allLiquidation.'))return;
     const coin=x.channel==='trades'&&x.data?.[0]?.coin;
     queue.push([name,x,seen,!!coin&&!initial.has(coin)]);
     if(coin)initial.add(coin);
     if(queue.length>=300)flush();
   };
   w.onerror=()=>a.event(name,'transport_error');
   const ping=setInterval(()=>{
     if(Date.now()-(info.lastFrame||open)>60000||info.subscriptions<(hl?4:2)&&Date.now()-open>40000){
       w.close();return;
     }
     if(w.readyState===1)send(hl?{method:'ping'}:{op:'ping'});
   },18000);
   w.onclose=e=>{
     clearInterval(ping);sockets.delete(w);info.connected=false;a.event(name,'closed',e.code);
     const retry=Date.now()-open>120000?0:Math.min(7,attempt+1);
     if(!stopping)setTimeout(()=>connect(name,retry),Math.min(90000,1000*2**retry));
   };
 }
 function report(){
   const at=Date.now(),problems=[];
   let bytes;
   try{bytes=capacity()}catch(e){save({at,error:e.message});process.exit(77)}
   for(const [k,l] of Object.entries(links)){
     const age=at-(l.lastFrame||l.since);
     if(!l.connected||age>60000||l.subscriptions<(k==='bybit'?2:4))problems.push(k);
     if(at-l.since>120000&&age>100000&&l.connected)throw Error('stalled socket');
   }
   for(const coin of ['BTC','ETH'])for(const type of ['books','trades']){
     const key=type+'_'+coin;
     if(at-(a.last[key]?.source||0)>(type==='books'?30000:300000))problems.push(key);
   }
   const polls=db.prepare('SELECT * FROM polls').all();
   for(const [k,[,m]] of Object.entries(feeds)){
     const p=polls.find(x=>x.feed===k);
     if(!p?.success||p.error||at-p.success>(m+5)*60000)problems.push(k);
   }
   save({at,started,bytes,links,streams:a.last,polls,problems,rejected:bad});
 }
 process.on('SIGTERM',()=>{stopping=true;for(const s of sockets)s.close();flush();a.event('service','stop');db.close();process.exit(0)});
 for(const k in venues)connect(k);
 setInterval(flush,2000);
 setInterval(report,15000);
 setTimeout(report,5000);
 poll();
};
