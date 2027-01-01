import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import execution as ex
import bridge
import json, math, time, os, sqlite3, fcntl
from contextlib import closing
B=ex.BAR
ML=('price','activity','combined')
ST=('structure','levels','volume_reference')
KEYS=ML+ST

def observe(ml,st,c,i,n):
    inputs={}
    for key in ('ml',)+ST:
        if key=='ml':
            row=ml.execute('select issued,v,p from forecasts where a=? and i=?',(c,i)).fetchone()
        else:
            row=st.execute('select issued,v,probabilities from forecasts where id=? and i=?',(key+'_'+c,i)).fetchone()
        if not row or not (B*(i+1)<=row[0]<=n<B*(i+2)):return
        raw=json.loads(row[2])
        for k in ML if key=='ml' else (key,):
            p=raw.get(k if key=='ml' else 'detailed')
            if type(p) not in (int,float) or not 0<=p<=1:return
            inputs[k]=dict(p=p,v=row[1],issued=row[0])
    return inputs

def decide(inputs,history):
    # Learn only from earlier frozen predictions with confirmed outcomes.
    counts={}
    weights={}
    for k in KEYS:
        losses=[(old[k]['p']-y)**2 for old,y in history if old[k]['v']==inputs[k]['v']]
        counts[k]=len(losses)
        weights[k]=math.exp(max(-.7,min(.7,6*sum(.25-x for x in losses)/(32+len(losses)))))
    groups=[]
    for group in (ML,ST):
        total=sum(weights[k] for k in group)
        for k in group:weights[k]/=2*total
        groups.append(2*sum(weights[k]*inputs[k]['p'] for k in group))
    p=sum(groups)/2
    reason='long' if p>.5 else 'short'
    if (groups[0]-.5)*(groups[1]-.5)<=0:reason='family disagreement'
    elif .49<p<.51:reason='weak consensus'
    return dict(inputs=inputs,weights=weights,samples=counts,ml=groups[0],structure=groups[1],p=p,decision=reason)

def run(db,ml,st,books,n):
    db.execute('create table if not exists decisions(c,i,at,body,y,scored,primary key(c,i))')
    i=n//B-1
    with closing(sqlite3.connect(':memory:')) as feed:
        feed.execute('create table forecasts(a,i,v,issued,p)')
        for c in ex.COINS:
            for j, in db.execute('select i from decisions where c=? and y is null and i+4<=? order by i desc limit 128',(c,n//B)).fetchall():
                y=ml.execute('select y from outcomes where a=? and i=?',(c,j)).fetchone()
                z=st.execute('select y from scores where id=? and i=?',('structure_'+c,j)).fetchone()
                if y==z and y in ((0,),(1,)):
                    db.execute('update decisions set y=?,scored=? where c=? and i=?',(y[0],n,c,j))
            if db.execute('select 1 from decisions where c=? and i=?',(c,i)).fetchone():continue
            x=observe(ml,st,c,i,n)
            if not x:continue
            hist=[(json.loads(b)['inputs'],y) for b,y in db.execute('select body,y from decisions where c=? and scored<=? and i+4<=? order by i desc limit 120',(c,n,n//B))]
            d=decide(x,hist)
            bridge.register(d,c,i,n)
            db.execute('insert into decisions values(?,?,?,?,null,null)',(c,i,n,json.dumps(d)))
            if d['decision'] in ('long','short'):
                feed.execute('insert into forecasts values(?,?,?,?,?)',(c,i,1,n,json.dumps({'Central':d['p']})))
        report=ex.cycle(db,feed,books,n)
    data=report['data']
    rows=[]
    for c,j,t,b,y in db.execute('select c,i,at,body,y from decisions order by i desc,c limit 12'):
        d=json.loads(b)
        rows.append(dict(coin=c,target=ex.utc((j+2)*B),decision=d['decision'],knowledge=[x['test']+' '+x['phase'] for x in d.get('knowledge',[])],up=round(d['p'],5),ml=round(d['ml'],5),structure=round(d['structure'],5),observations=min(d['samples'].values()),actual_up=y))
    data['decisions']=rows
    data['knowledge']=bridge.summary(n)
    data['knowledge']['vetoes']=[dict(coin=c,target=ex.utc(t),tests=json.loads(detail)['veto']) for c,t,detail in db.execute("select coin,start,exit from orders where status='knowledge veto' order by start desc limit 12")]
    data['waiting_for']=[c for c in ex.COINS if not db.execute('select 1 from decisions where c=? and i=?',(c,i)).fetchone()]
    data['scored'],data['brier']=db.execute("select count(*),avg((json_extract(body,'$.p')-y)*(json_extract(body,'$.p')-y)) from decisions where y is not null").fetchone()
    return report

if __name__=='__main__':
    lock=open('state/lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    with closing(sqlite3.connect('state/ledger.db')) as db,closing(ex.read('trackb-ml/state/research.sqlite')) as ml,closing(ex.read('trackb-structure/state/structure.sqlite')) as st,closing(ex.read('market-archive/state/events.db')) as books:
        with db:
            raw=json.dumps(run(db,ml,st,books,int(time.time()*1000)),allow_nan=False)
        Path('state/new').write_text(raw)
        os.replace('state/new','state/report.json')
