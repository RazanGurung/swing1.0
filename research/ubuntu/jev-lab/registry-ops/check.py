import json,hashlib,time,datetime,sys
from pathlib import Path
base=Path.home()/'jev-lab'
out=base/'research/runtime/registry'
def check(ok,what):
    if not ok:raise SystemExit("Failed registry check: "+what)
def doc(rel):
    return json.loads((out/rel).read_bytes())
manifest=doc('manifest.json')
age=time.time()-datetime.datetime.fromisoformat(manifest['generated_at']).timestamp()
check(0<=age<1200,'manifest age')
for name,record in manifest['data']['files'].items():
    raw=(out/name).read_bytes()
    check(len(raw)==record['bytes'] and len(raw)<8*1024*1024 and hashlib.sha256(raw).hexdigest()==record['sha256'],name)
summary=doc('summary.json')['data']
check(summary['total_registered']>=16,'models')
check(summary['historical_import']['historical_forecasts']==25584,'history')
check(doc('exporter_status.json')['data']['state']=='ok','exporter')
if time.time()<1800000000:
    check(doc('validation.json')['data']['sealed'],'sealed')
check(not (out/'predictions/ml-frozen-vol7-move.json').exists(),'sealed forecasts')
if '--published' not in sys.argv:
    for name,digest in json.loads((base/'registry-ops/build.json').read_text()).items():
        check(hashlib.sha256((base/'jev'/name).read_bytes()).hexdigest()==digest,name)
print('Verified',summary['total_registered'],'models, 25584 historical forecasts and all manifest digests')
