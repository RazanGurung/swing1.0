"""Evaluate recorded work without trading metrics or changes to scientific policy."""
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from orchestration.queue_v1 import ROOT, now
from orchestration.quality_policy import RULES, flags
from orchestration.research_feedback import diagnostic

VERSION='research_performance_v1'
TYPES={'autonomous_market_proposal','autonomous_experiment_proposal'}
METHODS={'catalog_directional_response_v1','prospective_expansion_pilot_v1'}


def encoded(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fraction(n,d):
    return dict(numerator=n,denominator=d,rate=n/d if d else None)


def counts(values):
    return dict(sorted(Counter(values).items()))


def obj(raw):
    try:
        v=json.loads(raw)
        return v if isinstance(v,dict) else {}
    except (TypeError,ValueError):
        return {}


def read_draft(root,ref):
    if not ref:
        return {},None
    base=(root/'drafts').resolve()
    p=(root/ref).resolve()
    if p.parent!=base or p.suffix!='.json' or not p.is_file() or p.stat().st_size>2_000_000:
        return {},None
    raw=p.read_bytes()
    return obj(raw),sha(raw)


def exposure(d):
    if isinstance(d.get('context'),dict):
        return d['context'].get('review_feedback',{}).get('adaptive_policy',{})
    for msg in d.get('configuration',{}).get('messages',[]):
        if msg.get('role')=='user':
            return obj(msg.get('content')).get('review_feedback',{}).get('adaptive_policy',{})
    return {}


def screen(d):
    raw=d.get('raw_response',{}).get('message',{}).get('content','')
    body=obj(raw)
    if not body:
        return set()
    found=flags(str(body.get('assessment','')))
    for h in body.get('hypotheses',[]) if isinstance(body.get('hypotheses'),list) else []:
        if isinstance(h,dict):
            found |= flags(str(h.get('claim',''))+' '+str(h.get('title','')))
    return found


def issues(reason):
    r=(reason or '').lower()
    tags=set()
    if 'volume' in r and 'baseline' in r:
        tags.add('baseline')
    if 'falsifier' in r or 'effect' in r:
        tags.add('effect')
    return tags


def tasks(q,r,root):
    """One issue per draft and category, even if two plans share a draft."""
    tables={x[0] for x in q.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    plans={x['hypothesis_id']:x for x in q.execute('SELECT * FROM experiment_plans')}
    proposals={}
    grouped=defaultdict(list)
    for h in r.execute('SELECT id,status,rationale,prompt_version FROM hypotheses ORDER BY id'):
        why=obj(h['rationale'])
        if why.get('type') not in TYPES:
            continue
        hid=h['id']
        p=plans.get(hid)
        state=p['status'] if p else 'unplanned'
        proposals[hid]=dict(status=h['status'],plan=state,version=h['prompt_version'])
        if why.get('draft_reference'):
            grouped[why['draft_reference']].append(hid)
    rows=[]
    seen=set()
    def add(role,key,attempt,ref,state,reason=None,code=None,origin='worker'):
        if ref and ref in seen:
            return
        if ref:
            seen.add(ref)
        d,digest=read_draft(root,ref)
        ids=grouped.get(ref,[])
        tags=screen(d)
        if code in RULES:
            tags.add(code)
        for hid in ids:
            if hid in plans and plans[hid]['status']=='needs_review':
                tags.update(issues(plans[hid]['reason']))
        if state=='technical':
            tags=set()
        if state=='ok' and not ids:
            state='unlinked'
        if state=='ok' and any(proposals[i]['plan']=='needs_review' for i in ids):
            state='review'
        policy=exposure(d)
        rows.append(dict(role=role,task=key,attempt=attempt,origin=origin,status=state,
                         model=d.get('model'),version=d.get('prompt_version'),
                         created=d.get('created_at',''),draft=ref,digest=digest,ids=ids,
                         reason=reason,flags=sorted(tags),policy=policy.get('evaluation_id'),
                         exposed=[k for k in policy.get('codes',[]) if k in RULES]))
    for x in q.execute('SELECT * FROM event_investigations ORDER BY event_id'):
        if not x['finished_at']:
            continue
        err=x['error']
        technical=any(k in (err or '').lower() for k in ('interrupt','timed out','timeout','urlopen','connection','http error'))
        state='ok' if not err else ('technical' if technical else 'rejected')
        add('market',x['event_id'],1,x['draft_reference'],state,
            code=diagnostic(err) if err else None,origin='legacy')
    for x in q.execute("SELECT * FROM investigation_attempts WHERE status!='running' ORDER BY event_id,attempt"):
        error=x['reason']
        state={'registered':'ok','abstained':'abstained'}.get(x['status'],'rejected')
        if error in ('transport','interrupted','partial_registry'):
            state='technical'
        add('market',x['event_id'],x['attempt'],x['draft'],state,error,
            {'source':'reference'}.get(error,error))
    if 'analysis_attempts' in tables:
        for x in q.execute('SELECT * FROM analysis_attempts ORDER BY job_id,attempt'):
            technical=any(k in (x['error'] or '').lower() for k in ('timeout','timed out','connection','urlopen','refused','http error'))
            add('analysis',x['job_id'],x['attempt'],x['draft'],'technical' if technical else 'rejected',code=x['correction'])
    for j in q.execute("SELECT * FROM jobs WHERE job_type='general_analysis' AND status IN ('awaiting_review','completed','failed') ORDER BY id"):
        add('analysis',j['id'],j['attempts'],j['output_reference'],'technical' if j['status']=='failed' else 'ok')
    for ref in sorted(set(grouped)-seen):
        d,_=read_draft(root,ref)
        add('market' if d.get('event_id') else 'analysis',d.get('event_id') or d.get('experiment_id'),
            None,ref,'ok',origin='external_or_untracked')
    return sorted(rows,key=lambda x:(x['created'],str(x['draft']))),proposals


def review_stats(q,r):
    eligible={row['id']:obj(row['metrics_json']) for row in r.execute(
        "SELECT id,metrics_json,methodology_version FROM experiments WHERE status='completed'")
        if row['methodology_version'] in METHODS}
    statuses={}
    for x in q.execute("SELECT * FROM scientific_reviews WHERE critic_version='scientific_critic_v1'"):
        eid=x['experiment_id']
        if eid not in eligible:
            continue
        if x['status']=='failed':
            statuses[eid]='audit_error'
            continue
        report=obj(x['report_json'])
        evidence=r.execute("""SELECT e.data_json FROM experiment_evidence l JOIN evidence e
            ON e.id=l.evidence_id WHERE l.experiment_id=? AND l.role='context'""",(eid,)).fetchall()
        observations=obj(evidence[0][0]).get('observations') if len(evidence)==1 else None
        valid=(x['status']=='audited_unvalidated' and report.get('reproduction_passed') is True
               and report.get('promotion_allowed') is False and isinstance(observations,list)
               and bool(observations) and sha(encoded(observations).encode())==
               report.get('evidence_sha256')==eligible[eid].get('evidence_sha256'))
        statuses[eid]='reproduced' if valid else 'integrity_alert'
    totals=Counter(statuses.values())
    return dict(eligible=len(eligible),pending=len(eligible)-len(statuses),
                reproduced=fraction(totals['reproduced'],len(statuses)),
                audit_errors=totals['audit_error'],integrity_alerts=totals['integrity_alert'],
                experiment_status=statuses)


def score(rows,proposals):
    plan=Counter(h['plan'] for h in proposals.values())
    status=Counter(h['status'] for h in proposals.values())
    judged=status['supported']+status['rejected']
    active=sum(plan[k] for k in ('waiting_data','completed','running'))
    summary=dict(total=len(proposals),statuses=dict(status),plans=dict(plan),
                 supported=fraction(status['supported'],judged),rejected=fraction(status['rejected'],judged),
                 unique_measurements=active,shared_measurements=plan['related_plan'],
                 needs_review=plan['needs_review'])
    runs=[x for x in rows if x['origin']!='external_or_untracked']
    tasks_by_id=defaultdict(list)
    cohorts=defaultdict(list)
    mistakes=defaultdict(set)
    for x in rows:
        for flag in x['flags']:
            mistakes[flag].add((x['role'],x['task']))
    for x in runs:
        tasks_by_id[x['role'],x['task']].append(x)
        if x['attempt']==1 and x['digest'] and x['status'] in ('ok','rejected','review'):
            cohorts[x['role'],x['model'],x['version']].append(x)
    successful=eligible=assisted=assisted_success=0
    assisted_tasks={(x['role'],x['task']) for x in rows if x['origin']=='external_or_untracked'}
    for key,group in tasks_by_id.items():
        group.sort(key=lambda x:x['attempt'])
        if group[-1]['attempt']>1 and group[-1]['status'] in ('ok','rejected','review'):
            if key in assisted_tasks:
                assisted+=1
                assisted_success+=int(group[-1]['status']=='ok')
            elif any(x['status']=='rejected' for x in group[:-1]):
                eligible+=1
                successful+=int(group[-1]['status']=='ok')
    comparisons=[]
    for (role,model,version),group in cohorts.items():
        def clean(items):
            return fraction(sum(x['status']=='ok' and not x['flags'] for x in items),len(items))
        before=clean([x for x in group if not x['policy']])
        after=clean([x for x in group if x['policy']])
        comparisons.append(dict(role=role,model=model,prompt_version=version,
            without_policy=before,with_policy=after,observed_rate_change=
            after['rate']-before['rate'] if before['denominator'] and after['denominator'] else None))
    frequency=Counter(k for x in rows for k in x['flags'])
    repeats={k:len(v) for k,v in mistakes.items()}
    recent=[x for x in rows if x['status'] in ('review','rejected','ok') and x['digest']][-32:]
    weighted=Counter()
    for i,x in enumerate(recent):
        for k in x['flags']:
            weighted[k]+=i+1
    priority=sorted(weighted,key=lambda k:(-weighted[k],k))[:3]
    return dict(proposals=summary,attempts=counts(x['status'] for x in runs),
        missing_drafts=sum(not x['digest'] for x in rows),
        untracked_drafts=len(rows)-len(runs),worker_retry_recovery=fraction(successful,eligible),
        retries_with_external_history=fraction(assisted_success,assisted),flagged_drafts=dict(frequency),
        distinct_tasks_flagged=repeats,recurring_across_tasks=sorted(k for k,n in repeats.items() if n>1),
        priority_codes=priority,first_attempts=comparisons,
        recurrence_after_feedback={k:fraction(sum(k in x['flags'] for x in runs if k in x['exposed'] and
            x['digest'] and x['status'] in ('ok','review','rejected')),
            sum(k in x['exposed'] and bool(x['digest']) and x['status'] in ('ok','review','rejected') for x in runs))
            for k in RULES},
        interpretation='Operational checks only. Flagged wording requires review. First attempts are grouped by role, model and prompt version. Observed changes cannot establish causality. No automatic scientific promotion.')


def evaluate(root=ROOT):
    queue=root/'storage/jev_orchestrator.db'
    research=root/'storage/jev_research.db'
    with closing(sqlite3.connect(queue.as_uri()+'?mode=rw',uri=True,timeout=3)) as q, \
         closing(sqlite3.connect(research.as_uri()+'?mode=ro',uri=True,timeout=3)) as r:
        q.row_factory=r.row_factory=sqlite3.Row
        q.execute('BEGIN')
        r.execute('BEGIN')
        rows,proposals=tasks(q,r,root)
        report=score(rows,proposals)
        report['reproduction']=review_stats(q,r)
        report['finding_statuses']=counts(x[0] for x in r.execute('SELECT validation_status FROM findings'))
        report['version']=VERSION
        source=encoded(dict(rows=rows,proposals=proposals))
        body=encoded(report)
        fingerprint=sha((body+'\n'+source).encode())
        r.rollback()
        q.rollback()
        with q:
            q.execute('BEGIN IMMEDIATE')
            q.execute("""CREATE TABLE IF NOT EXISTS research_evaluations_v1(
                id INTEGER PRIMARY KEY, evaluated_at TEXT NOT NULL, fingerprint TEXT NOT NULL,
                report TEXT NOT NULL, sources TEXT NOT NULL)""")
            q.execute("""CREATE TABLE IF NOT EXISTS research_evaluation_health(
                id INTEGER PRIMARY KEY CHECK(id=1), checked_at TEXT, error TEXT)""")
            last=q.execute('SELECT id,fingerprint FROM research_evaluations_v1 ORDER BY id DESC LIMIT 1').fetchone()
            if not last or last['fingerprint']!=fingerprint:
                q.execute('INSERT INTO research_evaluations_v1(evaluated_at,fingerprint,report,sources) VALUES(?,?,?,?)',
                          (now(),fingerprint,body,source))
            q.execute('INSERT OR REPLACE INTO research_evaluation_health VALUES(1,?,NULL)',(now(),))
        return report


def run():
    try:
        report=evaluate()
        print('Research quality assessment:',report['proposals']['total'],'proposals, corrections',report['priority_codes'])
    except Exception as exc:
        print('Research quality assessment unavailable:',type(exc).__name__)
        try:
            with closing(sqlite3.connect((ROOT/'storage/jev_orchestrator.db').as_uri()+'?mode=rw',uri=True,timeout=2)) as q,q:
                q.execute('UPDATE research_evaluation_health SET checked_at=?,error=? WHERE id=1',(now(),type(exc).__name__))
        except sqlite3.Error:
            pass


def latest(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='research_evaluation_health'").fetchone():
        return None
    row=db.execute("""SELECT e.id,e.evaluated_at,e.fingerprint,e.report,h.checked_at,h.error
        FROM research_evaluations_v1 e CROSS JOIN research_evaluation_health h ORDER BY e.id DESC LIMIT 1""").fetchone()
    if not row:
        return None
    age=(datetime.now(timezone.utc)-datetime.fromisoformat(row[4])).total_seconds()
    state='error' if row[5] else ('current' if 0<=age<=4200 else 'stale')
    return dict(id=row[0],evaluated_at=row[1],fingerprint=row[2],report=json.loads(row[3]),
                checked_at=row[4],state=state)


if __name__=='__main__':
    print(encoded(evaluate()))
