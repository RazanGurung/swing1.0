import sys, tempfile, json
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent)); sys.path.insert(0,str(HERE))
import fixtures as F
import engine as E
tmp=Path(tempfile.mkdtemp())
w=F.World(tmp/'home', drift=0.0)
slot=400-1+0  # decisions for slot i: now in [B(i+1), B(i+2)); target=(i+2)B
slot=398
now=F.B*(slot+1)+900_000
w.put_forecasts(slot, F.strong_probs(True))
w.all_engines(now, slot)
eng=E.Engine(tmp/'home'/'fusion-lab', tmp/'home', clock=lambda: now)
eng.set_meta('epoch_ms',0)
print(eng.sim_error)
print(json.dumps(eng.observe(),default=str)[:1500])
for r in eng.db.execute("select portfolio_id,asset,action,leverage,margin_usd,no_trade_reason,p_fused,uncertainty,ev_usd,regime,regime_fallback from fusion_decisions"):
    print(dict(r))
import central_view as cv
with eng.sim.feeds(eng.paths.feed_db, eng.paths.books_db) as (feed, books):
    print(cv.market(feed, books, eng.sim.mech, 'BTC', now, eng.proto))
print('--- positions')
target=(slot+2)*F.B
for now2 in (target+600_000, target+4*F.H, target+8*F.H+900_000):
    e2=E.Engine(tmp/'home'/'fusion-lab', tmp/'home', clock=lambda n=now2: n)
    r=e2.positions(now2)
    print(now2-target, json.dumps(r['portfolios']['fusion-primary']))
for r in e2.db.execute("select position_id,status,net_pnl_usd,fees_usd,funding_usd,entry_px,exit_px,exit_reason,evidence,flags from fusion_position_results where position_id like 'P-fusion-primary%'"):
    print(dict(r))
import portfolio as PF
print(PF.reconcile(e2.sim,e2.db,'fusion-primary',10000))
print(PF.reconcile(e2.sim,e2.db,'fusion-ablation-fixed-1x',10000))
print('--- analysis/evaluator/publish')
w.central_decides(slot,'BTC',0.7,'long',now+1000,y=1)
w.central_order('BTC',target,0.7,'closed',pnl=20.0,leverage=3)
w.central_order('ETH',target,0.7,'closed',pnl=-10.0,leverage=3)
import analysis, evaluator, publish
t3=target+9*F.H
e3=E.Engine(tmp/'home'/'fusion-lab', tmp/'home', clock=lambda: t3)
print(analysis.run(e3,t3))
print(evaluator.run(e3,t3))
print(publish.run(e3,t3))
pub=tmp/'home'/'jev-lab/research/runtime/fusion'
print(sorted(p.name for p in pub.iterdir())[:30])
print(json.dumps(json.loads((pub/'overview.json').read_text())['data']['portfolios'][0])[:600])
print(json.dumps(json.loads((pub/'verification.json').read_text())['data']['conclusion']))
trade=sorted((pub/'trades').iterdir())[0]
print(json.dumps(json.loads(trade.read_text())['data']['attribution'])[:900])
print(json.dumps(json.loads((pub/'comparison.json').read_text())['data']['windows']['MATCHED_SINCE_START']['comparisons'][:1])[:700])
