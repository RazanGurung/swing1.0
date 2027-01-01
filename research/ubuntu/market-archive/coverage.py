"""Run on Ubuntu for read-only, bounded archive coverage diagnostics."""
import sqlite3,time,json,datetime,zlib
from pathlib import Path
root=Path(__file__).resolve().parent/'state'
db=sqlite3.connect((root/'events.db').as_uri()+'?mode=ro',uri=True,timeout=.2)
db.execute('pragma query_only=ON')
now=time.time_ns()//1000000
health=json.loads((root/'health.json').read_text())
def utc(t):
    return datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).isoformat() if t else None
def rows(sql,*args):
    return db.execute(sql,args).fetchall()
start=now-3600000
report=dict(generated=utc(now),heartbeat_age_s=(now-health['at'])/1000,
    issues=health.get('problems',[health.get('error')]),streams={},releases={})
for k,n,added,first,last,source,minutes in rows('''select stream,sum(received),sum(inserted),
    min(first_ms),max(last_ms),max(max_source),count(*) from coverage
    where minute>=? group by stream''',start//60000):
    report['streams'][k]=dict(received=n,unique_saved=added,first=utc(first),last=utc(last),
        latest_source=utc(source),active_minute_buckets=minutes)
for coin in ['BTC','ETH']:
    books=rows('select t,seen,depth from books where coin=? and bucket>=? order by bucket',coin,start//5000)
    if books:
        gaps=[b[0]-a[0] for a,b in zip(books,books[1:])]
        entry=report['streams'].setdefault('books_'+coin,{})
        entry.update(latest_depth=[len(x) for x in json.loads(zlib.decompress(books[-1][2],-15))],
            max_interval_ms=max(gaps,default=None),last_lag_ms=books[-1][1]-books[-1][0])
    report['streams'].setdefault('trades_'+coin,{})['initial_batch_count']=rows(
        'select count(*) from trades where coin=? and t>=? and initial=1',coin,start)[0][0]
for k,t,ok,error in rows('select feed,attempt,success,error from polls'):
    report['releases'][k]=dict(last_attempt=utc(t),last_success=utc(ok),error=error)
report['recent_log']=rows('select at,feed,event,detail from log order by rowid desc limit 10')
print(json.dumps(report,indent=2))
db.close()
