"""Pure paper-decision adapter. Missing, invalid or stale permissions never veto."""
import json,math
from pathlib import Path
B=14400000
FILE=Path('/home/rajan/knowledge-lab/state/public/policy.json')
def summary(n):
    try:
        p=json.loads(FILE.read_text())
        return dict(status='current' if 0<=n-p['at']<=150000 and 0<=n-p['validation_at']<=720000 else 'stale',
                    studies=p['studies'],rules=p['rules'],updated_ms=p['at'],required_pairs=24)
    except Exception:return dict(status='unavailable')
def read(n):
    p=json.loads(FILE.read_text())
    if p['version']!=1 or not 0<=n-p['at']<=150000 or not 0<=n-p['validation_at']<=720000:return {}
    return p['signals']

def match(signals,c,i,n,action):
    if action not in ('long','short'):return []
    target=(i+2)*B
    if not (target-B<=n<target+300000):return []
    found=[]
    for x in signals.get(c+':'+str(i),[]):
        if (x['opposes']==action and x['since']<i*B and x['detected']<=n and
            x['state'] in ('shadow','active') and x['qualified'] is True):
            if x['state']=='active' and not (x['count']>=24 and x['passed'] is True and x['enabled']<i*B):continue
            found.append(dict(key=x['key'],test=x['test'],phase=x['state'],evidence=x['evidence']))
    return found

def register(d,c,i,n):
    try:
        hits=match(read(n),c,i,n,d['decision'])
        if hits:d['knowledge']=hits
    except Exception:pass

def block(db,c,t,p,n):
    try:
        i=t//B-2
        row=db.execute('select at,body from decisions where c=? and i=?',(c,i)).fetchone()
        if not row or not row[0]<t<=n<t+300000:return []
        d=json.loads(row[1])
        frozen=d.get('knowledge',[])
        if not frozen or d['p']!=p or d['decision']!=('long' if p>.5 else 'short'):return []
        current=match(read(n),c,i,n,d['decision'])
        return [x['test'] for x in frozen if x['phase']=='active' and x in current]
    except Exception:return []
