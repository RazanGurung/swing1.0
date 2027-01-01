"""Independent paper knowledge decisions and immutable paired evidence."""
import sys,sqlite3,json,math,time,os,datetime as dt,hashlib
from pathlib import Path
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parent))
import worker as research
from bridge import B
HOME=Path('/home/rajan')
DAY=86400000
N=24
dump=research.dump
def ro(path):
    db=sqlite3.connect('file:'+str(HOME/path)+'?mode=ro',uri=True,timeout=.15)
    db.execute('pragma query_only=on')
    db.row_factory=sqlite3.Row
    return db

def schema(d):
    d.executescript("""
    create table if not exists rules(k primary key,id,spec,proof,since,state,enabled,reason,reviewed);
    create table if not exists pairs(k,c,i,at,phase,status,delta,detail,primary key(k,c,i));
    create table if not exists changes(k,at,state,reason,primary key(k,at,state));
    create table if not exists cycles(at primary key,summary);
    """)
def validate(s,v,rank):
    a=.05/(rank*(rank+1))
    return (s['protocol']==1 and s['coin'] in ('BTC','ETH') and s['direction'] in ('up','down')
        and s['hours'] in (4,8,24,48) and s['metric'] in ('mean_directional_return','continuation_rate','reversal_rate')
        and v['result'] in ('higher','lower') and v['alpha']==a and 0<v['p']<=a
        and len(v['cohort_deltas'])==2 and all(math.isfinite(z) and z*(1 if v['result']=='higher' else -1)>0 for z in v['cohort_deltas']))
def verify(src,r,now):
    s=json.loads(r['spec'])
    v=json.loads(r['decision'])
    if r['k']!=research.digest(s) or not validate(s,v,r['id']):return False
    rows=[]
    for t,event,val,raw in src.execute('select t,event,val,source from observations where k=? order by t',(r['k'],)):
        o=json.loads(raw)
        if not (research.eligible(o,r['start'],s['hours']) and o['prospective_eligible']==1 and
                o['future_observed_at_ms']<=o['measured_at_ms']<=now and
                (o['symbol'],o['direction'],o['horizon_hours'],o['open_time_ms'],o['triggered'])==
                (s['coin'],s['direction'],s['hours'],t,event) and
                val==research.value(s['metric'],o['directional_return_pct'])):return False
        rows.append((t,event,val))
    g=research.select(rows,s['hours'])
    return len(g)==2 and all(len(x)==50 for x in g) and research.verdict(g,r['id'],r['k'])==v

def admit(db,src,n):
    valid=set()
    for r in src.execute('select * from tests where decision is not null order by id'):
        k=r['k']
        if json.loads(r['decision'])['result']=='inconclusive':continue
        old=db.execute('select proof from rules where k=?',(k,)).fetchone()
        if old and old[0]!=r['decision']:continue
        if not old:
            if not verify(src,r,n):continue
            db.execute("insert into rules values(?,?,?,?,?,'shadow',null,'Awaiting paired outcomes',?)",(k,r['id'],r['spec'],r['decision'],n,n))
            db.execute("insert into changes values(?,?,'shadow','Independent replication verified')",(k,n))
        valid.add(k)
    return valid

def gate(values,rank):
    if len(values)<N:return False
    x=values[:N]
    w=sum(v>0 for v in x)
    p=sum(math.comb(N,i) for i in range(w,N+1))/2**N
    return p<=.05/(rank*(rank+1)) and min(sum(x[:12]),sum(x[12:]),sum(x)-max(x))>0

def transition(state,values,recent,rank,n,last):
    if state=='shadow' and len(values)>=N:
        if gate(values,rank):return 'active','Fixed paired test passed'
        return 'retired','Fixed paired test failed'
    if state=='active':
        if n-last>90*DAY:return 'retired','No comparable evidence for 90 days'
        if len(recent)>=8 and sum(recent[-8:])<=0:return 'retired','Last eight comparisons lost benefit'
        if sum(recent)<=-100:return 'retired','Cumulative opportunity cost reached USD 100'
    return None

def collect(db,central,k,n):
    for c,i,at,body in central.execute("select c,i,at,body from decisions where at>=? and at<=? and json_type(body,'$.knowledge')='array' order by i",(n-3*DAY,n)):
        d=json.loads(body)
        for hit in d['knowledge']:
            if hit['key']!=k or at>=(i+2)*B:continue
            db.execute("insert or ignore into pairs values(?,?,?,?,?,'pending',null,null)",(k,c,i,at,hit['phase']))
    for c,i,phase in db.execute("select c,i,phase from pairs where k=? and status='pending' order by i",(k,)).fetchall():
        start=(i+2)*B
        if n<start+2*B:continue
        order=central.execute('select status,entry,exit,pnl from orders where coin=? and start=? and model="Central"',(c,start)).fetchone()
        if not order or order[0] in ('open','pending'):continue
        status,entry,exit_json,pnl=order
        reason='unfilled'
        detail=dict(order_status=status)
        score=None
        if status=='closed' and phase=='shadow':
            entry=json.loads(entry)
            exit=json.loads(exit_json)
            risk=exit.get('settlement',exit)
            if risk.get('coverage_gap',True) or risk.get('blocked') or any(p['method']!='sampled oracle' for p in risk['payments']):
                reason='incomplete market coverage'
            elif exit['at']>start+2*B+300000:reason='late exit'
            else:
                score=-pnl
                detail.update(entry=entry['at'],exit=exit['at'],reason=exit['reason'],leverage=entry['leverage'])
        elif status=='knowledge veto' and phase=='active':
            x=central.execute('select entry,results,done from trials where coin=? and start=?',(c,start)).fetchone()
            if not x or not x[2]:continue
            e=json.loads(x[0])
            level=str(e['selected'])
            if not e.get('clean',False):reason='incomplete counterfactual coverage'
            else:
                score=-json.loads(x[1])[level]
                detail.update(level=level,source='withheld trade simulation')
        if score is not None:
            if not math.isfinite(score):raise ValueError('nonfinite result')
            if db.execute("select 1 from pairs where k=? and status='scored' and abs(i-?)<2",(k,i)).fetchone():
                score=None
                reason='overlap'
            else:
                reason='scored'
                detail.update(baseline=-score,veto=0,settled=n)
        db.execute('update pairs set status=?,delta=?,detail=? where k=? and c=? and i=?',(reason,score,dump(detail),k,c,i))

def signal(r,events,n,count):
    s=json.loads(r['spec'])
    v=json.loads(r['proof'])
    side=1 if s['direction']=='up' else -1
    if s['metric']=='reversal_rate':side*=-1
    if v['result']=='lower':side*=-1
    for e in events:
        t=e['open_time_ms']
        x=json.loads(e['evidence_json'])
        if not (t>r['since'] and e['symbol']==s['coin'] and x['direction']==s['direction'] and x['triggered'] and
                t+B<=e['observed_at_ms']<=t+B+1800000 and e['observed_at_ms']<=e['detected_at_ms']<=n):continue
        yield s['coin']+':'+str(t//B),dict(test='B-%04d'%r['id'],key=r['k'],since=r['since'],state=r['state'],
            qualified=True,passed=r['state']=='active',count=count,enabled=r['enabled'],opposes='short' if side>0 else 'long',
            detected=e['detected_at_ms'],evidence=v['sha256'])

def cycle(db,src,central,events,n):
    stamp=src.execute('select max(at) from runs').fetchone()[0]
    if stamp is None or not 0<=n-stamp<=720000:raise ValueError('stale hypothesis worker')
    valid=admit(db,src,n)
    policy=dict(at=n,version=1,validation_at=stamp,signals={},rules=[],studies=src.execute('select count(*) from tests').fetchone()[0])
    for r in db.execute('select * from rules order by id').fetchall():
        k=r['k']
        collect(db,central,k,n)
        scored=db.execute("select phase,delta,at from pairs where k=? and status='scored' order by i",(k,)).fetchall()
        before=[v for phase,v,_ in scored if phase=='shadow']
        after=[v for phase,v,_ in scored if phase=='active']
        state=r['state']
        change=transition(state,before,after,r['id'],n,max([r['enabled'] or n]+[t for phase,v,t in scored if phase=='active']))
        if k not in valid and state!='retired':change=('retired','Validation missing or changed')
        if change:
            state,reason=change
            db.execute('update rules set state=?,reason=?,enabled=?,reviewed=? where k=?',(state,reason,n if state=='active' else r['enabled'],n,k))
            db.execute('insert into changes values(?,?,?,?)',(k,n,state,reason))
            r=db.execute('select * from rules where k=?',(k,)).fetchone()
        if state!='retired':
            for tag,hit in signal(r,events,n,len(before)):
                policy['signals'].setdefault(tag,[]).append(hit)
        policy['rules'].append(dict(test='B-%04d'%r['id'],state=state,shadow=len(before),needed=N,
            shadow_gain_usd=round(sum(before),5),feedback=len(after),feedback_usd=round(sum(after),5),reason=r['reason']))
    db.execute('insert into cycles values(?,?)',(n,dump(policy['rules'])))
    return policy
if __name__=='__main__':
    with closing(sqlite3.connect('state/knowledge.db')) as d,closing(ro('hypothesis-lab/state/lab.db')) as h,closing(ro('central-lab/state/ledger.db')) as c,closing(ro('jev-lab/research/storage/jev_orchestrator.db')) as q:
        d.row_factory=sqlite3.Row
        schema(d)
        now=time.time_ns()//1000000
        h.execute('begin')
        events=q.execute("select * from market_events where detector_version='expansion_v1' and open_time_ms>=?",((now//B-2)*B,)).fetchall()
        with d:
            policy=cycle(d,h,c,events,now)
        Path('state/public/tmp').write_text(dump(policy))
        os.replace('state/public/tmp','state/public/policy.json')
        print(research.utc(now),policy['studies'],'studies',len(policy['rules']),'verified rules')
