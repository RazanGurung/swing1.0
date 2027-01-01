"""Feedback is diagnostic or exploratory. It never changes execution permissions."""
import json
import re
import sqlite3
from contextlib import closing
from orchestration.queue_v1 import QUEUE_DB

CORRECTIONS = {
    'number':'No numbered labels or numeric prose. Use only the supplied evidence IDs.',
    'reference':'Cite only the exact evidence IDs present in this input.',
    'duplicate':'Choose distinct, nonredundant testable hypotheses.',
    'length':'Use one short phrase per field and no extra commentary.',
    'baseline':'Use all non-triggered controls for event_vs_baseline, never just low volume.',
    'effect':'Align metric and prediction. A falsifier must describe the opposite effect.',
    'format':'Use the exact JSON schema, nonempty fields and approved measurement inputs.',
}


def diagnostic(error):
    message=str(error).lower()
    for fragment,key in [('attribution','attribution'),('certainty','certainty'),('numerical','number'),('evidence','reference'),('duplicate','duplicate'),
                         ('truncated','length'),('baseline','baseline'),('effect','effect')]:
        if fragment in message:
            return key
    return 'format'


def lessons(db,experiment_id=None):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    from orchestration.quality_policy import active
    output={}
    policy = active(db)
    if policy:
        output['adaptive_policy']=policy
    if 'analysis_attempts' in tables:
        keys=db.execute("""SELECT correction FROM analysis_attempts WHERE correction IS NOT NULL
            ORDER BY (experiment_id=?) DESC, rowid DESC LIMIT 6""",(experiment_id,))
        output['corrections']=list(dict.fromkeys(CORRECTIONS[r[0]] for r in keys if r[0] in CORRECTIONS))[:3]
    if 'scientific_reviews' in tables:
        rows=db.execute("""SELECT experiment_id,report_json FROM scientific_reviews
            WHERE status='audited_unvalidated' AND critic_version='scientific_critic_v1'
            ORDER BY (experiment_id=?) DESC, reviewed_at DESC LIMIT 3""",(experiment_id,))
        reports=[]
        for eid,raw in rows:
            review=json.loads(raw)
            if not review.get('reproduction_passed') or review.get('promotion_allowed') is not False:
                continue
            stats=review['statistics']
            reports.append(dict(experiment_id=eid,metric=review['metric'],
                event_n=stats['event_n'],baseline_n=stats['baseline_n'],
                event_blocks=stats['event_blocks'],successful_resamples=stats['successful_resamples'],
                small_sample=stats['event_n']<30,exploratory_only=True))
        output['review_diagnostics']=reports
    return output


def for_analysis(eid):
    with closing(sqlite3.connect(QUEUE_DB.as_uri()+'?mode=ro',uri=True)) as db:
        return lessons(db,eid)


def check_prose(text,ids):
    if any(ref not in ids for ref in re.findall(r'\bE\d+\b',text)):
        raise ValueError('Unknown evidence reference in prose')
    if re.search(r'\d',re.sub(r'\bE\d+\b','',text)):
        raise ValueError('Disallowed numerical restatement')


def check_contrast(h):
    spec=h['test_spec']
    if spec['comparison']!='event_vs_baseline':
        return
    if re.search(r'\b(?:low|lower)[ -]+volume\b',h['test'],re.I):
        raise ValueError('Incompatible baseline')
    if spec['family']!='directional_response' or spec['expected_effect'] not in ('higher','lower'):
        return
    # Catch explicit contradictory effect words. Ambiguous prose is not scientific proof.
    expected=spec['expected_effect']
    opposite='higher' if expected=='lower' else 'lower'
    for key,wrong in [('claim',opposite),('falsifier',expected)]:
        terms=set(re.findall(r'\b(?:higher|lower)\b',h[key].lower()))
        if terms=={wrong}:
            raise ValueError('Contradictory effect in '+key)
