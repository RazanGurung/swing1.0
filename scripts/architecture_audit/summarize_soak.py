#!/usr/bin/env python3
"""Summarize saved soak observations without changing the running harness."""
import argparse
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'performance-results/architecture-audit-2026-09-28'
parser = argparse.ArgumentParser()
parser.add_argument('--write', action='store_true')
parser.add_argument('--report-dir', type=Path, default=OUT)
parser.add_argument('--boundary', default='2026-09-29T00:00:00Z')
args = parser.parse_args()
OUT = args.report_dir.resolve()
final_path = OUT / 'soak-final.json'
# The harness writes soak-report.json on completion; checkpoint exists earlier.
for candidate in ['soak-report.json', 'soak.json', 'soak-final.json']:
    if (OUT / candidate).exists():
        final_path = OUT / candidate
        break
path = final_path if final_path.exists() else OUT / 'soak-checkpoint.json'
data = json.loads(path.read_text())
samples = data.get('samples', [])
valid = [s for s in samples if s.get('state', {}).get('chart')]
duration_by_tf = {'2h': 7200000, '4h': 14400000}
canonical_failures = []
indicator_failures = []
owner_failures = []
scanner_false_ready = []
readiness_counts = {}
for s in valid:
    at = s['state'].get('now', s['at'])
    chart = s['state']['chart']
    selection = chart.get('selection', {})
    tf = selection.get('timeframe')
    for name in ['canonicalInvalidCount', 'canonicalDuplicateCount', 'canonicalOutOfOrderCount']:
        if chart.get(name, 0):
            canonical_failures.append({'at': s['at'], 'name': name, 'value': chart[name]})
    session = selection.get('chartSession', {})
    if session.get('status') == 'ready' and any(session.get(k) != selection.get(k) for k in ['coin', 'timeframe']):
        owner_failures.append({'at': s['at'], 'selection': selection})
    for name, interval in [('indicatorSource', duration_by_tf.get(tf)), ('rvwapIndicatorSource', 14400000)]:
        source = chart.get(name) or {}
        stamp = source.get('lastTime')
        if interval and stamp and stamp * 1000 + interval > at:
            indicator_failures.append({'at': s['at'], 'name': name, 'lastTime': stamp, 'interval': interval})
    evaluations = (s['state'].get('scanner') or {}).get('evaluations', [])
    for evaluation in evaluations:
        state = evaluation.get('readiness', 'unknown')
        readiness_counts[state] = readiness_counts.get(state, 0) + 1
        if state == 'ready' and not (evaluation.get('candleEligibility') or {}).get('eligible'):
            scanner_false_ready.append({'at': s['at'], 'evaluation': evaluation})

boundary = int(datetime.fromisoformat(args.boundary.replace('Z', '+00:00')).timestamp() * 1000)
before = [s for s in valid if s['at'] < boundary and s['state']['chart'].get('selection', {}).get('timeframe') == '4h']
after = [s for s in valid if s['at'] >= boundary and s['state']['chart'].get('selection', {}).get('timeframe') == '4h']
def boundary_sample(s):
    c = s['state']['chart']
    return {'at': s['at'], 'selection': c.get('selection'),
            'lastClosed': c.get('lastClosedExchangeCandle'),
            'indicatorSource': c.get('indicatorSource'), 'rvwapIndicatorSource': c.get('rvwapIndicatorSource')}
def metric(s, name, field='auditMetrics'):
    for line in s.get(field, []):
        if line.startswith(name + ' '):
            return float(line.split()[-1])
    return None
def stats(name, field='auditMetrics'):
    values = [metric(s, name, field) for s in samples]
    values = [v for v in values if v is not None]
    return {'first': values[0], 'last': values[-1], 'max': max(values)} if values else None
last = samples[-1] if samples else {}
summary = {
    'artifact': path.relative_to(ROOT).as_posix(),
    'startedAt': data.get('startedAt'), 'finishedAt': data.get('finishedAt'),
    'updatedAt': data.get('updatedAt'), 'requestedDurationMs': data.get('durationMs'),
    'samples': len(samples), 'validChartSamples': len(valid),
    'observedSampleSpanMs': samples[-1]['at'] - samples[0]['at'] if samples else 0,
    'maxIntervalGapMs': max((s.get('intervalGapMs') or 0 for s in samples), default=0),
    'exceptions': len(data.get('exceptions', [])), 'consoleErrors': len(data.get('consoleErrors', [])),
    'samplingFailures': len(data.get('failures', [])),
    'interceptedMutations': len(data.get('interceptedExecution', [])),
    'canonicalFailures': canonical_failures, 'ownerFailures': owner_failures,
    'formingIndicatorFailures': indicator_failures, 'scannerFalseReady': scanner_false_ready,
    'scannerReadinessEvaluationCounts': readiness_counts,
    'lastHydration': (last.get('state', {}).get('scanner') or {}).get('hydration'),
    'switches': data.get('switches'),
    'boundaryUtc': args.boundary,
    'boundaryObserved': bool(before and after),
    'beforeBoundary': boundary_sample(before[-1]) if before else None,
    'afterBoundary': boundary_sample(after[0]) if after else None,
    'auditServer': {name: stats(name) for name in ['go_goroutines', 'go_memstats_heap_alloc_bytes',
        'process_resident_memory_bytes', 'process_cpu_seconds_total', 'pez_market_upstream_subscriptions',
        'pez_market_subscription_shed_total']},
    'productionServer': {name: stats(name, 'productionMetrics') for name in ['go_goroutines',
        'go_memstats_heap_alloc_bytes', 'process_resident_memory_bytes']},
    'qualifications': (['Default 800 weight/min admission with reused public snapshot; no keys or funded execution.',
        'Bounded post-repair boundary observation, not a repeat of the original 4h20 audit.',
        'Separate interaction and scanner-resume runs precede this observation.'] if OUT.name != 'architecture-audit-2026-09-28' else ['Deliberately reduced hydration budget and filtered startup snapshot.',
        'Initial UI-performance page and short diagnostic pages shared primary-tab coordination.',
        'Logger coreReady field is invalid; raw readiness strings are summarized here.',
        'Queue-drop metric spelling was absent from original sampling filter; capture separately.',
        'No keys or funded execution; source-equivalent frontend rebuild, not identical deployment hashes.']),
}
if args.write:
    (OUT / 'soak-summary.json').write_text(json.dumps(summary, indent=2) + '\n')
compact = {k: summary[k] for k in ['artifact', 'updatedAt', 'finishedAt', 'samples', 'validChartSamples',
    'observedSampleSpanMs', 'exceptions', 'samplingFailures', 'boundaryObserved', 'lastHydration']}
compact.update({k: len(summary[k]) for k in ['canonicalFailures', 'ownerFailures',
    'formingIndicatorFailures', 'scannerFalseReady']})
print(json.dumps(compact))
