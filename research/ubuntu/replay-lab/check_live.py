import sys,time,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from replaylab import config as C,db as D,parity as P,sources as S
p=C.Paths(*sys.argv[1:])
proto,sha=C.load_protocol()
t=int(time.time()*1000)
d=D.open_db(p.db)
D.migrate(d,t)
src=S.Sources(p)
gen=src.candles.pin()
live=S.ro(p.home/'jev-lab/research/storage/jev_market.db')
series={}
for r in live.execute("select symbol,open_time_ms,close_time_ms,open,high,low,close,volume,trade_count,observed_at_ms,prospective from candle_observations where symbol in ('BTC','ETH') and timeframe='4h' and close_time_ms<observed_at_ms and observed_at_ms<=? order by observed_at_ms",(t,)):
 a,k,end,o,h,l,c,v,n,seen,pros=r
 series.setdefault((a,k),dict(asset=a,interval='4h',open_ms=k,close_ms=end,o=float(o),h=float(h),l=float(l),c=float(c),v=float(v),n=n,first_seen_ms=seen,prospective=pros))
live.close()
class First:
 def rows(self,a,iv,lo,hi):
  return (r for (coin,k),r in series.items() if a==coin and lo<=k<=hi)
assets=['BTC','ETH']
lo=max(min(k for coin,k in series if coin==a) for a in assets)
hi=min(max(k for coin,k in series if coin==a) for a in assets)
meta=dict(first=lo,last=hi,scope='BTC ETH 4h first recorded vs archive; archive save time is not original availability',generation=gen)
for a in assets:
 rows=list(src.candles.rows(a,'4h',lo,hi))
 assert len(rows)==len({r['open_ms'] for r in rows})
 meta[a]=dict(archive=len(rows),live=sum(1 for r in First().rows(a,'4h',lo,hi)),prospective=sum(r['prospective'] for r in First().rows(a,'4h',lo,hi)))
tally=P.market_data_parity(First(),src.candles,assets,['4h'],proto,lo,hi,source_ids=('collector:first','archive'))
src.candles.check_generation()
rid,g=P.record_run(d,'A',tally,sha,proto,t,hi,'abe34a3',meta)
print(rid,meta,tally.summary(),{k:v['status'] for k,v in g.items()})
