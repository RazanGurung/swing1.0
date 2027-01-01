"""Paper-only, pre-entry limits and execution selection. No trade or outcome writes."""
import hashlib,json,math,sqlite3,time
from contextlib import closing
from pathlib import Path
from adapters import Input
from pre import candidates as C, state, limits, decide
from configuration import dump, APPROVED_EXITS

DIR=Path(__file__).parent/'pre'
def protocol(name):
    return json.loads((DIR/(name+'.json')).read_text())

def stable_file(path):
    info=path.stat()
    sidecars=[]
    for suffix in ('-wal','-journal'):
        try:
            x=Path(str(path)+suffix).stat()
        except FileNotFoundError:
            sidecars.append(None)
            continue
        if x.st_size:
            raise ValueError('pending execution journal')
        sidecars.append((x.st_ino,x.st_ctime_ns))
    return info.st_ino,info.st_size,info.st_ctime_ns,sidecars

def execution(path,asset,t):
    proto=protocol('execution')
    try:
        return select_from(path,asset,t,proto,'?mode=ro')
    except sqlite3.OperationalError as e:
        if 'readonly' not in str(e) and 'unable to open' not in str(e):
            raise
    # No SQLite sidecar creation under Landlock. Reject any concurrent change.
    before=stable_file(path)
    result=select_from(path,asset,t,proto,'?mode=ro&immutable=1')
    if before!=stable_file(path):
        raise ValueError('execution ledger changed')
    return result

def select_from(path,asset,t,proto,uri):
    with closing(sqlite3.connect(path.as_uri()+uri,uri=True,timeout=.10)) as db:
        deadline=time.monotonic()+.45
        db.set_progress_handler(lambda: int(time.monotonic()>deadline),1000)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('BEGIN')
        db.execute("CREATE TEMP VIEW eligible AS SELECT * FROM main.simulations WHERE simulated_ms>0 AND simulated_ms<="+str(int(t)))
        db.execute('PRAGMA query_only=ON')
        pol=db.execute("SELECT * FROM exec_policies WHERE policy_id='adaptive_execution@1'").fetchone()
        e,x,why=decide.resolve_configs(db,proto,pol,t,asset)
    if e not in [dict(kind=k) for k in ('immediate','reduced','staged')]+[dict(kind='delay',delay_ms=300000)]:
        raise ValueError('unsupported entry')
    if x not in [dict(kind='central'),dict(kind='risk_budget'),dict(kind='hybrid',trail_bps=100)]:
        raise ValueError('unsupported exit')
    return dict(entry_policy=e['kind'],exit_policy=x['kind'],policy_id='adaptive_execution@1',
                selected={k:v['selected_policy'] for k,v in why.items()})

def risk(ctx,p):
    m,pf,t=ctx['market'],ctx['portfolio'],ctx['now']
    if not all(0<=t-m[k]<=120000 for k in ('mark_ms','quote_ms')):
        raise ValueError('stale/future quote or mark')
    if not all(math.isfinite(m[k]) and m[k]>0 for k in ('bid','ask','capacity','maximum','sigma_1h')) or m['ask']<m['bid']:
        raise ValueError('invalid market')
    proto=protocol('risk')
    E=pf['equity']
    peak=max(E,pf['peak'])
    dd=(peak-E)/peak
    margin=pf['base_margin']*(.5 if dd>=p['dd_scale_at'] else 1)
    level=state.level_for(dd,proto['drawdown']['enter'])
    lim=limits.Limits(proto,E,max(0,E-pf['cash']),sum(o['notional'] for o in pf['open']),len(pf['open']),level)
    budget=min(lim.max_trade_budget_usd,p['risk_budget_frac']*E)
    plans={}
    for side in (1,-1):
        c=dict(side=side,entry_px=m['ask' if side==1 else 'bid'],bid=m['bid'],ask=m['ask'],capacity=m['capacity'],
               max_venue_leverage=m['maximum'],funding_rate_hourly=m.get('funding_rate'),budget_usd=budget,
               stress=p['stop_sigma']*m['sigma_1h']*math.sqrt(8))
        rows=C.candidates(c,lambda lev:margin,lim)
        cap=C.max_feasible(rows)
        plans[str(side)]=dict(maximum_feasible_leverage=cap,decision='LIMIT_ONLY' if cap else 'NO_TRADE',
                              recommended_leverage=None,risk_budget_usd=budget,margin=margin,level=level,
                              eligible=[r['leverage'] for r in rows if r['eligible']])
    return dict(plans=plans,policy_id='risk-hard-limits@1',quote_ms=m['quote_ms'],mark_ms=m['mark_ms'])

def prepare(ctx,p,pid,path,clock,cache):
    t=ctx['now']
    items={}
    for name,key in [('risk','use_risk_engine'),('execution','use_exec_engine')]:
        if not p[key]: continue
        try:
            if name=='risk':
                data=risk(ctx,p)
            else:
                a=ctx['asset']
                if a not in cache: cache[a]=execution(path,a,t)
                data=cache[a]
            status,reason='AVAILABLE',''
        except Exception as err:
            status,reason,data='FALLBACK_REQUIRED',type(err).__name__+' '+str(err)[:90],{}
        generated=clock()
        body=dump(dict(source='pre1',asset=ctx['asset'],portfolio=pid,target=ctx['target_ms'],cutoff=t,generated=generated,
                       engine=name,status=status,data=data,error=reason))
        sid='pre1-'+hashlib.sha256(body.encode()).hexdigest()[:24]
        items[name]=(Input(name,status,sid+' '+reason,generated,sid,data),body)
    return items

