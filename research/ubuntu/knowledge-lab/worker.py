"""Independent directional-response research. All upstream files opened read-only."""
import datetime as dt, json, sqlite3, time, hashlib, math, random, os, sys
from contextlib import closing
from pathlib import Path
from statistics import median,fmean
sys.path.insert(0,str(Path(__file__).resolve().parent))
import history
LAB=Path('/home/rajan/jev-lab')
history.STATE=LAB/'history/state'
BAR=14400000
CUTOFF=1782864000000  # 2026-07-01 UTC, exclude later holdout data
def utc(ms):return dt.datetime.fromtimestamp(ms/1000,dt.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(x):return hashlib.sha256(dump(x).encode()).hexdigest()
def ro(p):
    db=sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True,timeout=.15)
    db.execute('pragma query_only=on')
    db.row_factory=sqlite3.Row
    return db
def value(metric,r):
    if metric=='continuation_rate':return 100*int(r>0)
    if metric=='reversal_rate':return 100*int(r<0)
    return r
def describe(rows):
    a=[v for _,flag,v in rows if flag]
    b=[v for _,flag,v in rows if not flag]
    return dict(events=len(a),controls=len(b),delta=round(fmean(a)-fmean(b),5) if a and b else None)
def historical(bars,s):
    data={r['t']:(float(r['o']),float(r['c']),float(r['v'])) for r in bars if r['t']+BAR<=CUTOFF}
    if not data:raise ValueError('missing archive')
    step=s['hours']//4
    rows=[]
    for t in sorted(data):
        if any(t+j*BAR not in data for j in range(-20,step+1)):continue
        o,c,v=data[t]
        sign=1 if s['direction']=='up' else -1
        if (c-o)*sign<=0:continue
        vol=median(data[t-j*BAR][2] for j in range(1,21))
        if vol<=0:continue
        event=abs(c/o-1)>=.02 and v/vol>=1.5
        change=100*sign*(data[t+step*BAR][1]/c-1)
        rows.append((t,event,value(s['metric'],change)))
    return dict(**describe(rows),first=utc(min(data)),end=utc(max(data)+BAR),candles=len(data),
                sha256=digest(rows),early=describe(rows[:len(rows)//2]),late=describe(rows[len(rows)//2:]))
def compile_plan(row):
    p=json.loads(row['plan_json'])
    x=p['test_spec']
    sym=p.get('symbol') or row['event_coin']
    direction=p.get('direction') or row['event_direction']
    metric=x['metric']
    hours=x['horizon_hours']
    effect=x['expected_effect']
    if (sym not in ('BTC','ETH') or direction not in ('up','down') or
        metric not in ('continuation_rate','reversal_rate','mean_directional_return') or
        hours not in (4,8,24,48) or effect not in ('higher','lower','different') or
        x['family']!='directional_response' or x['comparison']!='event_vs_baseline' or
        set(x['inputs'])-{'candles','volume','forward_outcomes'}):
        raise ValueError('Unsupported scope or method')
    correction=''
    if row['status']=='needs_review':
        reason=row['reason']
        if reason not in ('Low-volume controls differ from the non-triggered baseline',
                           'Low-volume controls differ from the non-triggered baseline; lower reversal rate conflicts with title and falsifier'):
            raise ValueError('Ambiguous review issue. Original preserved.')
        correction='Derived test uses all non-triggered controls for the source asset and direction instead of low-volume controls.'
        if 'conflicts' in reason:
            effect='different'
            correction+=' Conflicting predictions replaced by a two-sided question.'
    return dict(coin=sym,direction=direction,metric=metric,hours=hours,protocol=1),effect,correction
def eligible(row,start,hours):
    close=row['open_time_ms']+BAR
    end=close+hours*3600000
    return (row['open_time_ms']>=start and close<=row['observed_at_ms']<=close+1800000
      and row['observed_at_ms']<=row['detected_at_ms']<end
      and end<=row['future_observed_at_ms']<=end+1800000)
def select(rows,hours):
    # Two sequential, disjoint cohorts. Select on time and trigger only.
    groups=[[]]
    bound=0
    counts=[0,0]
    for t,flag,v in rows:
        if t<bound or counts[flag]>=(10 if flag else 40):continue
        groups[-1].append((t,flag,v))
        bound=t+BAR+hours*3600000
        counts[flag]+=1
        if counts==[40,10]:
            if len(groups)==2:break
            groups.append([])
            counts=[0,0]
    return groups
def verdict(groups,rank,key):
    # Conditional randomization within cohorts, fixed horizon and one terminal test.
    diffs=[describe(g)['delta'] for g in groups]
    observed=abs(sum(diffs)/2)
    rng=random.Random(key)
    values=[[v for _,_,v in g] for g in groups]
    totals=list(map(sum,values))
    extreme=0
    for i in range(19999):
        simulated=0
        for vals,total in zip(values,totals):
            event=sum(rng.sample(vals,10))
            simulated+=event/10-(total-event)/40
        extreme+=abs(simulated/2)>=observed-1e-5
    p=(extreme+1)/20000
    alpha=.05/(rank*(rank+1))
    result='inconclusive'
    if p<=alpha and diffs[0]*diffs[1]>0:result='higher' if diffs[0]>0 else 'lower'
    return dict(result=result,p=p,alpha=alpha,cohort_deltas=diffs,sha256=digest(groups))
def schema(db):
    db.executescript("""
    create table if not exists tests(id integer primary key,k unique,spec,start,history,decision);
    create table if not exists links(hid,k,version,at,source,effect,correction,primary key(hid,k,version));
    create table if not exists observations(k,t,event,val,source,primary key(k,t));
    create table if not exists runs(at primary key,n,tests,measured);
    """)
def inputs():
    with closing(ro(LAB/'research/storage/jev_orchestrator.db')) as q:
        q.execute('begin')
        plans=[dict(r) for r in q.execute("""select p.*,e.symbol event_coin,json_extract(e.evidence_json,'$.direction') event_direction
          from experiment_plans p left join market_events e on e.id=json_extract(p.plan_json,'$.source_event_id') order by hypothesis_id""")]
        outcomes=[dict(r) for r in q.execute("""select o.*,e.open_time_ms,e.observed_at_ms,e.detected_at_ms
          from event_outcomes o join market_events e on e.id=o.event_id
          where o.prospective_eligible=1 and e.detector_version='expansion_v1' order by e.open_time_ms,e.id""")]
    return plans,outcomes
def archive(coin):
    key=coin+':4h'
    with closing(ro(history.STATE/'history.sqlite')) as h:
        h.execute('begin')
        name,_=history.active(h)
        cold={t:json.loads(raw) for t,raw in h.execute('select t,row from cold where k=? and t<?',(key,CUTOFF))}
    # Release the archive reader before decompressing the pinned snapshot.
    for _,_,live in history.read(history.STATE/name,key):
        for t,r in live.items():
            if t<CUTOFF:
                if t in cold:raise ValueError('duplicate history')
                cold[t]=r
        return [dict(zip(history.FIELDS,cold[t])) for t in sorted(cold)]
    raise ValueError('missing series')
def run(db,plans,outcomes,now):
    report={}
    cache={}
    for row in plans:
        hid='H-%06d'%row['hypothesis_id']
        try:s,effect,fix=compile_plan(row)
        except (KeyError,TypeError,ValueError) as err:
            report[hid]=dict(state='review required',reason=str(err),track=row['status'])
            continue
        k=digest(s)
        if not db.execute('select 1 from tests where k=?',(k,)).fetchone():
            db.execute('insert into tests(k,spec,start) values(?,?,?)',(k,dump(s),now))
        db.execute('insert or ignore into links values(?,?,?,?,?,?,?)',(hid,k,digest([row['plan_json'],effect,fix]),now,dump(row),effect,fix))
        if k not in cache:
            cache[k]=dict(s=s,ids=[])
        cache[k]['ids'].append((hid,effect,fix,row))
    db.commit()
    archives={}
    for k,group in cache.items():
        s=group['s']
        i,_,_,start,hist,decision=db.execute('select * from tests where k=?',(k,)).fetchone()
        if not hist:
            if s['coin'] not in archives:
                archives[s['coin']]=archive(s['coin'])
            hist=dump(historical(archives[s['coin']],s))
            db.execute('update tests set history=? where k=?',(hist,k))
        records=[o for o in outcomes if (o['symbol'],o['direction'],o['horizon_hours'])==(s['coin'],s['direction'],s['hours'])]
        for o in records:
            if not eligible(o,start,s['hours']) or o['measured_at_ms']>now:continue
            data=(k,o['open_time_ms'],o['triggered'],value(s['metric'],o['directional_return_pct']),dump(o))
            db.execute('insert or ignore into observations values(?,?,?,?,?)',data)
            if db.execute('select source from observations where k=? and t=?',data[:2]).fetchone()[0]!=data[-1]:
                raise ValueError('upstream observation changed')
        rows=list(db.execute('select t,event,val from observations where k=? order by t',(k,)))
        groups=select(rows,s['hours'])
        sample=describe(sum(groups,[]))
        if not decision and len(groups[-1])==50 and len(groups)==2:
            decision=dump(verdict(groups,i,k))
            db.execute('update tests set decision=? where k=?',(decision,k))
        result=json.loads(decision) if decision else None
        track_start=next((json.loads(r['plan_json']).get('start_ms') for _,_,_,r in group['ids'] if json.loads(r['plan_json']).get('start_ms')),None)
        counts=describe([(o['open_time_ms'],o['triggered'],0) for o in records if track_start and o['detected_at_ms']>=track_start and o['open_time_ms']+BAR>track_start])
        for hid,effect,fix,row in group['ids']:
            state='collecting'
            if result:
                state='inconclusive' if result['result']=='inconclusive' else ('supported in replication' if effect in (result['result'],'different') else 'contradicted in replication')
            report[hid]=dict(state=state,track=row['status'],track_counts=counts if track_start and not fix else None,
                spec=s,expected=effect,correction=fix,started=utc(start),shared=[a[0] for a in group['ids'] if a[0]!=hid],
                test='B-%04d'%i,history=json.loads(hist),forward=sample,eligible=len(rows),validation=result)
    pilot=json.loads((LAB/'research/runtime/publish/hypotheses.json').read_text())
    for item in pilot['items']:
        if item['id']!='H-000002':continue
        config=json.loads(item['rationale'])
        if config.get('protocol')!='prospective_expansion_pilot_v1':continue
        start=config['started_at_ms']
        counts={}
        for c in ('BTC','ETH'):
            for side in ('up','down'):
                counts[c+' '+side]=describe([(o['open_time_ms'],o['triggered'],0) for o in outcomes
                    if o['symbol']==c and o['direction']==side and o['horizon_hours']==24 and
                    o['detected_at_ms']>=start and o['open_time_ms']+BAR>start])
        report[item['id']]=dict(state='Track A pilot',pilot=counts)
    tests=len(cache)
    measured=db.execute('select count(*) from observations').fetchone()[0]
    db.execute('insert into runs values(?,?,?,?)',(now,len(plans),tests,measured))
    return dict(generated=utc(now),items=report,tests=tests,links=len(plans),corrected=sum(bool(r.get('correction')) for r in report.values()),observations=measured)
if __name__=='__main__':
    with closing(sqlite3.connect('state/lab.db')) as db:
        schema(db)
        with db:
            report=run(db,*inputs(),time.time_ns()//1000000)
        Path('state/report.tmp').write_text(dump(report))
        os.replace('state/report.tmp','state/report.json')
        print(report['generated'],report['tests'],report['links'])
