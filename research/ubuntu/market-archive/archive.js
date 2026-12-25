'use strict';
const {DatabaseSync}=require('node:sqlite');
const {deflateRawSync}=require('node:zlib');
const fs=require('node:fs');
const {createHash,randomUUID}=require('node:crypto');
const symbols=['BTC','ETH'];
const hash=s=>createHash('sha256').update(s).digest('hex');
const positive=x=>Number.isFinite(+x)&&+x>0;
const timestamp=(t,seen)=>Number.isSafeInteger(t)&&t>1500000000000&&t<=seen+30000;
const text=JSON.stringify;
function archive(file){
 const db=new DatabaseSync(file);
 db.exec(`PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA temp_store=MEMORY;
 PRAGMA cache_size=-8192; PRAGMA wal_autocheckpoint=512; PRAGMA busy_timeout=500;
 CREATE TABLE IF NOT EXISTS trades(coin TEXT,t INTEGER,tid INTEGER,seen INTEGER,side TEXT,px TEXT,sz TEXT,initial INTEGER,PRIMARY KEY(coin,t,tid)) WITHOUT ROWID;
 CREATE TABLE IF NOT EXISTS books(coin TEXT,bucket INTEGER,t INTEGER,seen INTEGER,bid TEXT,ask TEXT,depth BLOB,PRIMARY KEY(coin,bucket)) WITHOUT ROWID;
 CREATE TABLE IF NOT EXISTS liquidations(symbol TEXT,t INTEGER,side TEXT,px TEXT,sz TEXT,occurrence INTEGER,seen INTEGER,emitted INTEGER,PRIMARY KEY(symbol,t,side,px,sz,occurrence)) WITHOUT ROWID;
 CREATE TABLE IF NOT EXISTS news(id TEXT,version TEXT,seen INTEGER,published TEXT,ingested TEXT,metadata TEXT,PRIMARY KEY(id,version)) WITHOUT ROWID;
 CREATE TABLE IF NOT EXISTS releases(feed TEXT,seen INTEGER,digest TEXT,body BLOB,PRIMARY KEY(feed,seen)) WITHOUT ROWID;
 CREATE TABLE IF NOT EXISTS log(at INTEGER,feed TEXT,event TEXT,detail TEXT);
 CREATE TABLE IF NOT EXISTS polls(feed TEXT PRIMARY KEY,attempt INTEGER,success INTEGER,error TEXT);
 CREATE TABLE IF NOT EXISTS coverage(minute INTEGER,stream TEXT,received INTEGER,inserted INTEGER,first_ms INTEGER,last_ms INTEGER,min_source INTEGER,max_source INTEGER,PRIMARY KEY(minute,stream)) WITHOUT ROWID;`);
 const prepare=s=>db.prepare(s);
 const addTrade=prepare('INSERT OR IGNORE INTO trades VALUES(?,?,?,?,?,?,?,?)');
 const addBook=prepare('INSERT OR IGNORE INTO books VALUES(?,?,?,?,?,?,?)');
 const addLiq=prepare('INSERT OR IGNORE INTO liquidations VALUES(?,?,?,?,?,?,?,?)');
 const addNews=prepare('INSERT OR IGNORE INTO news VALUES(?,?,?,?,?,?)');
 const recent=prepare('SELECT digest FROM releases WHERE feed=? ORDER BY seen DESC LIMIT 1');
 const addRelease=prepare('INSERT INTO releases VALUES(?,?,?,?)');
 const count=prepare(`INSERT INTO coverage VALUES(?,?,1,?,?,?,?,?)
 ON CONFLICT(minute,stream) DO UPDATE SET received=received+1,inserted=inserted+excluded.inserted,
 last_ms=excluded.last_ms,min_source=min(min_source,excluded.min_source),max_source=max(max_source,excluded.max_source)`);
 const insertLog=prepare('INSERT INTO log VALUES(?,?,?,?)');
 const last={},buckets={};
 function record(k,seen,t,n){
   count.run(Math.floor(seen/60000),k,n,seen,seen,t,t);
   const prev=last[k]||{};
   last[k]={seen,source:Math.max(prev.source||0,t),inserted:(prev.inserted||0)+n};
 }
 function event(feed,kind,msg=''){insertLog.run(Date.now(),feed,kind,String(msg).slice(0,200))}
 function transaction(fn){
   db.exec('BEGIN IMMEDIATE');
   try {fn();db.exec('COMMIT')}catch(e){db.exec('ROLLBACK');throw e}
 }
 function accept(feed,x,seen,initial){
   const d=x.data;
   if(feed==='hyperliquid'&&x.channel==='trades'){
     for(const r of d){
       if(!symbols.includes(r.coin)||!timestamp(r.time,seen)||!Number.isSafeInteger(r.tid)||
           !['A','B'].includes(r.side)||!positive(r.px)||!positive(r.sz))throw Error('invalid trade');
       record('trades_'+r.coin,seen,r.time,addTrade.run(r.coin,r.time,r.tid,seen,r.side,r.px,r.sz,+initial).changes);
     }
   }else if(feed==='hyperliquid'&&x.channel==='l2Book'){
     const {coin,time:t,levels}=d,b=Math.floor(t/5000);
     if(!symbols.includes(coin)||!timestamp(t,seen)||levels.length!==2||
        !levels.every((a,i)=>a.length>0&&a.length<=100&&a.every((v,j)=>positive(v.px)&&positive(v.sz)&&
        Number.isInteger(v.n)&&(!j||(i?+v.px>+a[j-1].px:+v.px<+a[j-1].px))))||
        +levels[0][0].px>=+levels[1][0].px)throw Error('invalid book');
     let n=0;
     if(buckets[coin]!==b){
       n=addBook.run(coin,b,t,seen,levels[0][0].px,levels[1][0].px,deflateRawSync(text(levels))).changes;
       buckets[coin]=b;
     }
     record('books_'+coin,seen,t,n);
   }else if(feed==='bybit'&&x.topic?.startsWith('allLiquidation.')){
     const seq=new Map();
     for(const r of d){
       if(!symbols.some(a=>a+'USDT'===r.s)||!timestamp(r.T,seen)||!timestamp(x.ts,seen)||
          !['Buy','Sell'].includes(r.S)||!positive(r.p)||!positive(r.v))throw Error('invalid liquidation');
       const key=text([r.s,r.T,r.S,r.p,r.v]),i=seq.get(key)||0;seq.set(key,i+1);
       record('liquidations_'+r.s,seen,r.T,addLiq.run(r.s,r.T,r.S,r.p,r.v,i,seen,x.ts).changes);
     }
   }
 }
 function release(feed,raw,seen){
   if(feed==='jev'){
     const d=JSON.parse(raw);
     if(!d.configured||!d.items)throw Error('unavailable news');
     const items=[...(d.global||[]),...symbols.flatMap(s=>d.items[s]||[])];
     if(!items.length)throw Error('empty news');
     for(const x of items){
       if(!x.headline||!x.id||!x.publishedAt)continue;
       const meta=text([x.coin,x.headline,x.url,x.source,x.provider,x.scope,x.verification]);
       addNews.run(String(x.id),hash(meta+x.publishedAt),seen,x.publishedAt,x.ingestedAt||null,meta);
     }
   }else{
     if(feed.startsWith('series_')){
       const x=JSON.parse(raw);
       if(x.status!=='REQUEST_SUCCEEDED'||!x.Results?.series?.[0]?.data?.length)throw Error('BLS series unavailable');
       raw=text(x.Results.series);
     }else if(!raw.includes(feed==='calendar'?'BEGIN:VEVENT':feed==='fed'?'<item>':'<entry>'))throw Error('unrecognized feed');
     const digest=hash(raw);
     if(recent.get(feed)?.digest!==digest)addRelease.run(feed,seen,digest,deflateRawSync(raw));
   }
 }
 return {db,last,accept,transaction,event,release};
}
module.exports={archive};
if(require.main===module)require('./service.js').run(archive);
