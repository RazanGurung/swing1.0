"""Allowlisted, reversible adaptations. No generated instruction is executed."""
import json
import re
from datetime import datetime, timezone

RULES = {
    'baseline':'Controls include all non-triggered candles matched by market and direction.',
    'effect':'A directional falsifier predicts the opposite change in the same metric.',
    'attribution':'Never attribute a move to unobserved trading motives, positions or flows.',
    'certainty':'Avoid claiming significance, proven causation or guaranteed profitability.',
    'number':'Keep digits out of prose. Put evidence IDs only in evidence_ids.',
    'reference':'Use only the supplied evidence IDs.',
    'duplicate':'Choose a distinct eligible measurement or abstain.',
    'length':'Use short phrases and no extra commentary.',
    'format':'Use only fields in the supplied schema.',
}


def flags(text):
    """Conservative phrase screen. Flags are reasons for review, not findings."""
    result=set()
    if re.search(r'\b(?:is|was|are|were) (?:driven|caused|explained) by\b|\b(?:halted market makers|unwind positions|overextended short positions)\b',text,re.I):
        result.add('attribution')
    if re.search(r'\b(?:guarantees? (?:a )?profit|proves? causation|is statistically significant|is proven profitable)\b',text,re.I):
        result.add('certainty')
    return result


def active(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_evaluations_v1'").fetchone():
        return {}
    try:
        row=db.execute("""SELECT e.id,h.checked_at,e.report FROM research_evaluations_v1 e
            CROSS JOIN research_evaluation_health h WHERE h.error IS NULL
            ORDER BY e.id DESC LIMIT 1""").fetchone()
        if not row:
            return {}
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(row[1])).total_seconds()
        if not 0<=age<=4200:
            return {}
        codes=json.loads(row[2])['priority_codes']
        if not isinstance(codes,list):
            return {}
        codes=[c for c in codes if isinstance(c,str) and c in RULES][:3]
        if not codes:
            return {}
        return dict(evaluation_id=row[0], codes=codes, instructions=[RULES[c] for c in codes])
    except (ValueError,KeyError,TypeError,sqlite3.Error):
        return {}


def tighten(schema, policy, ids):
    """Only narrow generation. Independent validators still run on every draft."""
    codes=set(policy.get('codes',[]))
    props=schema['properties']['hypotheses']['items']['properties']
    if 'number' in codes:
        for field in ('title','claim','measurement','test','falsifier'):
            props[field]['pattern']=r'^[^0-9]+$'
        schema['properties']['assessment']['pattern']=r'^[^0-9]+$'
    if 'reference' in codes and len(ids)==1:
        props['evidence_ids']['maxItems']=1
