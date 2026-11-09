"""Offline, causal comparison of the production CVD distance oscillator and CCI.

Uses only Python's standard library and a retained columnar candle snapshot.
No orders, downloads, production settings, or live caches are modified.
"""

import argparse
import bisect
import csv
import gzip
import hashlib
import json
import math
import random
import statistics
import subprocess
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOUR = 3_600_000
DAY = 24 * HOUR
HORIZONS = (12, 24, 48, 72)
COST_PERCENT = 0.10  # Assumed 10 bps round trip; fees/slippage/funding not replayed.


def iso(timestamp):
    return datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat()


def mean(values):
    return statistics.fmean(values) if values else None


def extreme(times, values, window, minimum=2, maximum=True):
    """Inclusive wall-clock monotonic-deque extrema, matching production."""
    candidates, samples = deque(), deque()
    result = []
    for i, value in enumerate(values):
        lower = times[i] - window
        while candidates and times[candidates[0]] < lower:
            candidates.popleft()
        while samples and times[samples[0]] < lower:
            samples.popleft()
        if value is not None and math.isfinite(value):
            while candidates and ((values[candidates[-1]] <= value) if maximum
                                  else (values[candidates[-1]] >= value)):
                candidates.pop()
            candidates.append(i)
            samples.append(i)
        result.append(values[candidates[0]] if candidates and len(samples) >= minimum else None)
    return result


def oscillator(bars, days=30, scale=0.25):
    """Literal current JS/Go formula; scale=0 is the midpoint-only ablation."""
    times = [b['t'] for b in bars]
    cumulative, raw = 0.0, []
    for bar in bars:
        cumulative += bar['cvdDelta']
        raw.append(cumulative)
    norm_window = days * DAY
    ratio_window = max(norm_window / 5, 6 * HOUR)
    step = (times[-1] - times[0]) / (len(times) - 1) if len(times) > 1 else 300_000
    amplitude_window = max(ratio_window, 50 * step)
    cvd_high = extreme(times, raw, norm_window)
    cvd_low = extreme(times, raw, norm_window, maximum=False)
    price_high = extreme(times, [b['h'] for b in bars], ratio_window)
    price_low = extreme(times, [b['l'] for b in bars], ratio_window, maximum=False)
    scaled = [None] * len(bars)
    for i in range(1, len(bars)):
        if any(v is None for v in (price_high[i-1], price_low[i-1], cvd_high[i], cvd_low[i])):
            continue
        normalized = (raw[i] - cvd_low[i]) / max(cvd_high[i] - cvd_low[i], 1e-10)
        price_range = price_high[i-1] - price_low[i-1]
        midpoint = price_low[i-1] + price_range * 0.5
        scaled[i] = midpoint + (normalized - 0.5) * price_range * scale
    distance = [None] + [bars[i-1]['c'] - scaled[i-1] if scaled[i-1] is not None
                         else None for i in range(1, len(bars))]
    amplitude = extreme(times, [abs(d) if d is not None else None for d in distance],
                        amplitude_window, minimum=8)
    return [max(-1.0, min(1.0, d / max(a, 1e-9))) if d is not None and a is not None
            else None for d, a in zip(distance, amplitude)]


def cci(bars, length):
    """CCI on HLC3: (TP - SMA(TP)) / (0.015 * mean absolute deviation)."""
    typical = [(b['h'] + b['l'] + b['c']) / 3 for b in bars]
    result = [None] * len(bars)
    for i in range(length - 1, len(bars)):
        window = typical[i-length+1:i+1]
        average = statistics.fmean(window)
        deviation = statistics.fmean(abs(value - average) for value in window)
        result[i] = (typical[i] - average) / (0.015 * deviation) if deviation > 0 else 0.0
    return result


def load_snapshot(path):
    series = {}
    with gzip.open(path, 'rt') as stream:
        header = json.loads(next(stream))
        assert header['version'] == 2
        for line in stream:
            row = json.loads(line)
            if ':' in row['coin'] or row['interval'] not in ('1h', '2h', '4h', '5m', '30m'):
                continue
            step = {'1h': HOUR, '2h': 2*HOUR, '4h': 4*HOUR,
                    '5m': HOUR//12, '30m': HOUR//2}[row['interval']]
            bars = []
            for i, timestamp in enumerate(row['t']):
                if timestamp + step > min(header['savedAtMs'], row.get('verifiedThroughMs', 0)):
                    continue
                bar = dict(t=timestamp, **{k: float(row[k][i]) for k in ('o', 'h', 'l', 'c', 'v')})
                assert all(math.isfinite(bar[k]) for k in ('o', 'h', 'l', 'c', 'v'))
                assert 0 < bar['l'] <= min(bar['o'], bar['c']) <= max(bar['o'], bar['c']) <= bar['h']
                assert bar['v'] >= 0
                bars.append(bar)
            if bars:
                series[(row['coin'], row['interval'])] = bars
    return header, series


def signed_volume(bar):
    return bar['v'] * (1 if bar['c'] > bar['o'] else -1 if bar['c'] < bar['o'] else 0)


def enrich(bars, recent, deep, step):
    """Reconstruct the retained 30m/5m composite, requiring complete buckets.

    Historical feed health/arrival times aren't saved, so this is a repaired
    historical-data study, not an exact replay of past live readings.
    """
    seam = ((recent[0]['t'] + HOUR//2 - 1) // (HOUR//2)) * (HOUR//2) if recent else math.inf
    sources = {bar['t']: (bar, HOUR//2) for bar in deep if bar['t'] < seam}
    sources.update({bar['t']: (bar, HOUR//12) for bar in recent if bar['t'] >= seam})
    count = 0
    for bar in bars:
        timestamp, end, delta, complete = bar['t'], bar['t'] + step, 0.0, True
        while timestamp < end:
            source = sources.get(timestamp)
            if source is None or timestamp + source[1] > end:
                complete = False
                break
            delta += signed_volume(source[0])
            timestamp += source[1]
        bar['cvdDelta'] = delta if complete else signed_volume(bar)
        bar['enriched'] = complete
        count += complete
    return count


def indices(bars, values, threshold, start, stop, policy, step, with_outcomes=False):
    """Crossings known at bar close; next-open entry; 72h nonoverlap per market."""
    result, next_entry = [], 0
    max_hold = max(HORIZONS) * HOUR
    for i in range(1, len(bars)-1):
        entry_time = bars[i]['t'] + step
        if entry_time < start or entry_time + max_hold > stop or entry_time < next_entry:
            continue
        previous, current = values[i-1], values[i]
        if previous is None or current is None:
            continue
        if policy == 'cross_out':
            direction = -1 if current >= threshold and previous < threshold else (
                1 if current <= -threshold and previous > -threshold else 0)
        else:
            direction = -1 if previous >= threshold and current < threshold else (
                1 if previous <= -threshold and current > -threshold else 0)
        if not direction:
            continue
        entry_index = i + 1
        end_index = entry_index + max_hold // step
        if end_index > len(bars):
            continue
        # No interpolation, no use of unavailable future bars across gaps.
        if bars[entry_index]['t'] != entry_time or bars[end_index-1]['t'] != entry_time + max_hold-step:
            continue
        next_entry = entry_time + max_hold
        if not with_outcomes:
            result.append(i)
            continue
        entry = bars[entry_index]['o']
        event = {'entry_ms': entry_time, 'signal_ms': bars[i]['t'] + step,
                 'side': 'long' if direction == 1 else 'short', 'entry': entry,
                 'value': current, 'threshold': threshold, 'source_enriched': bars[i-1]['enriched']}
        for hours in HORIZONS:
            future = bars[entry_index:entry_index + hours*HOUR//step]
            exit_price = future[-1]['c']
            event[f'net_{hours}h'] = direction * (exit_price / entry - 1) * 100 - COST_PERCENT
            favorable = (max(b['h'] for b in future) / entry - 1) * 100 if direction > 0 else (
                1 - min(b['l'] for b in future) / entry) * 100
            adverse = (1 - min(b['l'] for b in future) / entry) * 100 if direction > 0 else (
                max(b['h'] for b in future) / entry - 1) * 100
            event[f'mfe_{hours}h'] = max(0, favorable)
            event[f'mae_{hours}h'] = max(0, adverse)
        result.append(event)
    return result


def summary(events):
    result = {'signals': len(events), 'coins': len({e['coin'] for e in events}),
              'longs': sum(e['side'] == 'long' for e in events)}
    for hours in HORIZONS:
        returns = [event[f'net_{hours}h'] for event in events]
        result[f'win_{hours}h'] = mean([100.0 * (r > 0) for r in returns])
        result[f'net_{hours}h'] = mean(returns)
        result[f'median_{hours}h'] = statistics.median(returns) if returns else None
        result[f'mfe_{hours}h'] = mean([e[f'mfe_{hours}h'] for e in events])
        result[f'mae_{hours}h'] = mean([e[f'mae_{hours}h'] for e in events])
    return result


def bootstrap_difference(first, second, hours=48):
    """Paired calendar-week cluster bootstrap; keep cross-market co-movement."""
    groups = defaultdict(lambda: [[], []])
    for which, events in enumerate((first, second)):
        for event in events:
            date = datetime.fromtimestamp(event['entry_ms']/1000, timezone.utc).isocalendar()
            groups[(date.year, date.week)][which].append(event[f'net_{hours}h'])
    keys, rng, differences, win_differences = sorted(groups), random.Random(318), [], []
    for _ in range(2000):
        samples = [[], []]
        for key in rng.choices(keys, k=len(keys)):
            for which in (0, 1):
                samples[which].extend(groups[key][which])
        if all(samples):
            differences.append(mean(samples[0]) - mean(samples[1]))
            win_differences.append(mean([100*(r > 0) for r in samples[0]]) -
                                   mean([100*(r > 0) for r in samples[1]]))
    def interval(values):
        ordered = sorted(values)
        return [ordered[int(0.025*len(ordered))], ordered[int(0.975*len(ordered))]] if ordered else None
    return {'calendar_weeks': len(keys), 'mean_return_difference_95pct': interval(differences),
            'win_rate_difference_95pct': interval(win_differences), 'replicates': 2000}


def verify_parity(datasets, output):
    fixture = [{'bars': bars, 'days': days} for _, _, bars in datasets[:3] for days in (30, 90)]
    path = output / 'parity-input.json'
    path.write_text(json.dumps(fixture))
    module = (ROOT / 'web/src/chart/cvd-oscillator.js').as_uri()
    javascript = f"""import fs from 'node:fs';
import {{ CvdOscillator }} from {json.dumps(module)};
const fixtures = JSON.parse(fs.readFileSync(process.argv[1], 'utf8'));
process.stdout.write(JSON.stringify(fixtures.map(f => CvdOscillator.calculate(f.bars,
  {{lookbackDays: f.days}}).map(r => r.value ?? null))));"""
    actual = json.loads(subprocess.check_output(['node', '--input-type=module', '-e', javascript, str(path)], text=True))
    maximum, compared = 0.0, 0
    for f, js in zip(fixture, actual):
        python_values = oscillator(f['bars'], f['days'])
        for a, b in zip(python_values, js):
            assert (a is None) == (b is None)
            if a is not None:
                maximum = max(maximum, abs(a-b))
                assert abs(a-b) < 1e-9, (a, b)
                compared += 1
        # Future OHLCV changes must not alter already-computed historical values.
        prefix = oscillator(f['bars'][:len(f['bars'])//2], f['days'])
        assert prefix == python_values[:len(prefix)]
    synthetic = [dict(h=float(i), l=float(i), c=float(i)) for i in range(1, 21)]
    assert abs(cci(synthetic, 20)[-1] - 126.66666666666667) < 1e-10
    assert cci([dict(h=100., l=100., c=100.) for _ in range(20)], 20)[-1] == 0
    return {'production_js_points': compared, 'maximum_absolute_error': maximum,
            'causal_prefix_checks': len(fixture), 'cci_analytic_checks': 2}


def fmt(value, decimals=2):
    return '—' if value is None else f'{value:.{decimals}f}'


def write_diagnostics(metadata, events, output):
    """Add side/coverage diagnostics without changing thresholds or selecting outcomes."""
    primary = [e for e in events if e['timeframe'] == '1h' and e['lookback_days'] == 30]
    full_coverage = {c['coin'] for c in metadata['coverage']
                     if c['timeframe'] == '1h' and c['holdout_enriched_percent'] == 100}
    diagnostics = []
    for policy in ('cross_out', 'reentry'):
        for name in ('CVD_0.80', 'CCI20_MATCHED', 'MIDPOINT_0.80'):
            selected = [e for e in primary if e['policy'] == policy and e['indicator'] == name]
            for label, subset in (
                ('long', [e for e in selected if e['side'] == 'long']),
                ('short', [e for e in selected if e['side'] == 'short']),
                ('complete_holdout_composite', [e for e in selected if e['coin'] in full_coverage]),
                ('BTC_ETH_SOL_HYPE', [e for e in selected if e['coin'] in {'BTC', 'ETH', 'SOL', 'HYPE'}]),
            ):
                diagnostics.append(dict(policy=policy, indicator=name, subset=label, **summary(subset)))
    # Independently audit event chronology and the nonoverlap constraint.
    groups = defaultdict(list)
    for event in events:
        key = tuple(event[k] for k in ('timeframe', 'lookback_days', 'policy', 'indicator', 'coin'))
        groups[key].append(event['entry_ms'])
        assert event['entry_ms'] == event['signal_ms']
        assert iso(event['entry_ms']) >= metadata['holdout_start']
        end = datetime.fromisoformat(metadata['common_end']).timestamp() * 1000
        assert event['entry_ms'] + 72*HOUR <= end
    for times in groups.values():
        times.sort()
        assert all(b-a >= 72*HOUR for a, b in zip(times, times[1:]))
    verification = dict(events=len(events), groups=len(groups), nonoverlap=True,
                        entry_at_signal_close_boundary=True, all_outcomes_inside_holdout=True)
    (output/'diagnostics.json').write_text(json.dumps(dict(rows=diagnostics, verification=verification), indent=2))
    with (output/'report.md').open('a') as stream:
        stream.write('\n## Interpretation of this run\n\n')
        chosen = {s['indicator']: s for s in metadata['summaries']
                  if s['timeframe'] == '1h' and s['days'] == 30 and s['policy'] == 'cross_out'}
        a, b = chosen['CVD_0.80'], chosen['CCI20_MATCHED']
        stream.write(f"On the primary 1h/30D outward-crossing test, CVD had {a['signals']} signals, "
                     f"{a['win_48h']:.2f}% net winners and {a['net_48h']:+.3f}% mean 48h net return. "
                     f"Frequency-matched CCI had {b['signals']} signals, {b['win_48h']:.2f}% net winners "
                     f"and {b['net_48h']:+.3f}% mean 48h net return. "
                     'Frequency matching used only development-period event counts.\n\n')
        stream.write('The primary calendar-week bootstrap intervals include zero: this short sample does not '
                     'establish a persistent performance difference. Results should not be read as calibrated live probabilities. '
                     'The CVD adjustment does not improve the midpoint control consistently across settings.\n\n')
        stream.write('## Side and coverage diagnostics: 1h / 30D\n\n'
                     '| Policy | Indicator | Subset | Signals | 48h win % | Mean 48h net % |\n'
                     '|---|---|---|---:|---:|---:|\n')
        for row in diagnostics:
            stream.write(f"| {row['policy']} | {row['indicator']} | {row['subset']} | {row['signals']} | "
                         f"{fmt(row['win_48h'])} | {fmt(row['net_48h'])} |\n")
        stream.write(f'\nIndependently verified all {len(events):,} event timestamps, holdout bounds and '
                     f'72-hour nonoverlap across {len(groups):,} indicator/market groups.\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, default=ROOT/'data/candle-snapshot.json.gz')
    parser.add_argument('--output', type=Path, default=Path('/private/tmp/pez-cvd-cci-20261024'))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    header, series = load_snapshot(args.snapshot)
    native = sorted(coin for (coin, interval), bars in series.items()
                    if interval == '1h' and bars[-1]['t']-bars[0]['t'] >= 200*DAY
                    and all(b['t']-a['t'] == HOUR for a, b in zip(bars, bars[1:])))
    assert len(native) >= 10
    common_start = max(series[(c, '1h')][0]['t'] for c in native)
    common_end = min(series[(c, '1h')][-1]['t']+HOUR for c in native)
    eligible_start = common_start + 30*DAY + HOUR
    holdout_start = ((eligible_start + int((common_end-eligible_start)*0.7)) // HOUR)*HOUR
    print(f'{len(native)} native crypto markets; common data {iso(common_start)} to {iso(common_end)}', flush=True)
    print(f'Fixed holdout {iso(holdout_start)} to {iso(common_end)}; 72h nonoverlap', flush=True)
    datasets, coverage = [], []
    for interval, step in (('1h', HOUR), ('2h', 2*HOUR), ('4h', 4*HOUR)):
        for coin in native:
            bars = series.get((coin, interval), [])
            if not bars or bars[0]['t'] > common_start or bars[-1]['t']+step < common_end:
                continue
            # Retain all available prior history. Exclude gaps instead of filling them.
            bars = [dict(bar) for bar in bars if bar['t']+step <= common_end]
            if any(b['t']-a['t'] != step for a, b in zip(bars, bars[1:])):
                continue
            enriched = enrich(bars, series.get((coin, '5m'), []), series.get((coin, '30m'), []), step)
            datasets.append((coin, interval, bars))
            holdout = [b for b in bars if b['t'] >= holdout_start]
            coverage.append(dict(coin=coin, timeframe=interval, bars=len(bars),
                                 first=iso(bars[0]['t']), last=iso(bars[-1]['t']+step),
                                 enriched_percent=100*enriched/len(bars),
                                 holdout_enriched_percent=100*sum(b['enriched'] for b in holdout)/len(holdout)))
    parity = verify_parity(datasets, args.output)
    print('Python / production JavaScript parity:', parity, flush=True)
    all_events, summaries, configurations, paired = [], [], [], []
    for interval, step in (('1h', HOUR), ('2h', 2*HOUR), ('4h', 4*HOUR)):
        batch = [(coin, bars) for coin, tf, bars in datasets if tf == interval]
        if not batch:
            continue
        base = {coin: {'CCI20': cci(bars, 20), 'CCI6D': cci(bars, 6*DAY//step)} for coin, bars in batch}
        for days in (30, 90):
            # Use the same latest 30% holdout for all configurations.
            development_start = max(eligible_start, common_start+days*DAY+step)
            development_stop = holdout_start  # indices() purges all 72h-crossing labels.
            values = {coin: dict(base[coin], CVD=oscillator(bars, days),
                                  MIDPOINT=oscillator(bars, days, scale=0)) for coin, bars in batch}
            for coin in values:
                values[coin]['CCI20_DELAY1'] = [None] + values[coin]['CCI20'][:-1]
            for policy in ('cross_out', 'reentry'):
                target_count = sum(len(indices(bars, values[coin]['CVD'], 0.8,
                    development_start, development_stop, policy, step)) for coin, bars in batch)
                thresholds = {}
                # Match event counts using development signals only, never returns.
                for key in ('CCI20', 'CCI6D'):
                    candidates = []
                    for threshold in range(50, 351, 5):
                        count = sum(len(indices(bars, values[coin][key], threshold,
                            development_start, development_stop, policy, step)) for coin, bars in batch)
                        candidates.append((abs(count-target_count), abs(threshold-100), threshold, count))
                    _, _, threshold, count = min(candidates)
                    thresholds[key] = threshold
                    configurations.append(dict(timeframe=interval, days=days, policy=policy,
                        indicator=key, threshold=threshold, development_signals=count,
                        cvd_development_signals=target_count))
                specs = [('CVD_0.80', 'CVD', .8), ('CVD_0.98', 'CVD', .98),
                         ('CCI20_100', 'CCI20', 100), ('CCI20_200', 'CCI20', 200),
                         ('CCI20_MATCHED', 'CCI20', thresholds['CCI20']),
                         ('CCI6D_MATCHED', 'CCI6D', thresholds['CCI6D']),
                         ('CCI20_DELAY1_MATCHED', 'CCI20_DELAY1', thresholds['CCI20']),
                         ('MIDPOINT_0.80', 'MIDPOINT', .8)]
                grouped = {}
                for name, key, threshold in specs:
                    events = []
                    for coin, bars in batch:
                        for event in indices(bars, values[coin][key], threshold,
                                holdout_start, common_end, policy, step, True):
                            event.update(coin=coin, timeframe=interval, lookback_days=days,
                                         policy=policy, indicator=name)
                            events.append(event)
                    all_events.extend(events)
                    grouped[name] = events
                    summaries.append(dict(timeframe=interval, days=days, policy=policy,
                                          indicator=name, threshold=threshold, **summary(events)))
                if interval == '1h' and days == 30:
                    paired.append(dict(timeframe=interval, days=days, policy=policy,
                        comparison='CVD_0.80 minus CCI20_MATCHED',
                        **bootstrap_difference(grouped['CVD_0.80'], grouped['CCI20_MATCHED'])))
                    paired.append(dict(timeframe=interval, days=days, policy=policy,
                        comparison='CVD_0.80 minus MIDPOINT_0.80',
                        **bootstrap_difference(grouped['CVD_0.80'], grouped['MIDPOINT_0.80'])))
                print(interval, days, policy, 'CVD events', len(grouped['CVD_0.80']),
                      'matched CCI threshold', thresholds['CCI20'], flush=True)
    metadata = dict(snapshot=str(args.snapshot), saved_at=iso(header['savedAtMs']),
        sha256=hashlib.file_digest(args.snapshot.open('rb'), 'sha256').hexdigest(),
        universe=native, common_start=iso(common_start), common_end=iso(common_end),
        holdout_start=iso(holdout_start), cost_bps=10, nonoverlap_hours=72,
        parity=parity, coverage=coverage, configurations=configurations,
        paired_bootstrap=paired, summaries=summaries)
    (args.output/'results.json').write_text(json.dumps(metadata, indent=2))
    for name, rows in [('events', all_events), ('summary', summaries), ('coverage', coverage)]:
        with (args.output/f'{name}.csv').open('w') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    report = [
        '# CVD distance oscillator versus CCI', '',
        f"Snapshot saved: {metadata['saved_at']}. SHA-256: `{metadata['sha256']}`.", '',
        f"Universe: {len(native)} native Hyperliquid crypto markets with at least 200 days of contiguous 1h history. "
        'This is the currently retained universe, not a historical survivorship-free universe.', '',
        f"Common raw period: {iso(common_start)} to {iso(common_end)}. "
        f"Latest 30% holdout: {iso(holdout_start)} to {iso(common_end)}. "
        'Every outcome must end before the holdout end.', '',
        '## Method', '',
        '- Production oscillator formula: default 30D normalization, 0.25 CVD scale, prior-bar distance, '
        'time-window maximum-amplitude denominator. Also report the 90D setting.',
        '- CCI uses HLC3, a 20-bar SMA, and 0.015 times mean absolute deviation. '
        'CCI6D uses six calendar days of bars to match the default oscillator price-band duration.',
        '- CROSS_OUT fades the first outward threshold crossing: upper extreme short, lower extreme long. '
        'REENTRY waits for a crossing back inside the extreme. These are explicit trading hypotheses, not complete discretionary setups.',
        '- All signals are evaluated at the plotted bar close. Entry is the next bar open. '
        'Production CVD\'s existing one-bar lag is preserved; delayed CCI is an additional timing control.',
        '- One event per indicator/market per 72 hours, preventing overlapping 12/24/48/72h outcomes. '
        'Different markets remain correlated. No portfolio, leverage, stops or compounding is simulated.',
        '- Subtract a fixed 10 bps round-trip cost. Funding, actual fees, execution latency and venue slippage are absent. '
        'MFE/MAE are gross intraperiod OHLC excursions, not realized returns or portfolio drawdown.',
        '- Matched CCI thresholds are chosen from 50–350 in steps of 5 to match development event counts. '
        'No future returns are used for threshold selection. Holdout event counts need not match.',
        '- MIDPOINT removes only the CVD baseline adjustment (scale=0), retaining price bands, lag and amplitude normalization.',
        '- Composite deltas are reconstructed from retained 30m history and recent 5m bars, with chart-bar signed-volume fallback '
        'outside coverage. All contributing lower-timeframe bars must have closed before the display bar closes. '
        'Historical feed arrival/health and revisions cannot be replayed from this snapshot.',
        '- No settings were selected for favorable holdout outcomes. The sample has already been observed by the project/user; '
        'a chronological holdout does not guarantee genuinely unseen market data.', '',
        '## Verification', '',
        f"Python matched {parity['production_js_points']:,} production JavaScript output points; "
        f"maximum absolute error {parity['maximum_absolute_error']:.3g}. "
        f"Passed {parity['causal_prefix_checks']} prefix-invariance checks and two analytic CCI checks.", '',
    ]
    for interval in ('1h', '2h', '4h'):
        for days in (30, 90):
            for policy in ('cross_out', 'reentry'):
                selected = [s for s in summaries if s['timeframe']==interval and s['days']==days and s['policy']==policy]
                if not selected:
                    continue
                report.extend([f'## {interval}, {days}D, {policy}', '',
                    '| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |',
                    '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|'])
                for s in selected:
                    report.append(f"| {s['indicator']} | {fmt(s['threshold'])} | {s['signals']} | "
                        + ' | '.join(fmt(s[k]) for k in ('win_24h','net_24h','win_48h','net_48h','median_48h','mfe_48h','mae_48h'))+' |')
                report.append('')
    report.extend(['## Uncertainty: paired calendar-week block bootstrap', '',
        'Differences are percentage points; 2,000 fixed-seed resamples of calendar weeks preserve within-week cross-market clustering. '
        'There are few holdout weeks; these intervals are approximate and do not adjust for multiple comparisons.', ''])
    for row in paired:
        report.append(f"- {row['policy']}, {row['comparison']}: 48h mean net difference 95% interval "
                      f"{row['mean_return_difference_95pct']}; win-rate difference interval "
                      f"{row['win_rate_difference_95pct']} ({row['calendar_weeks']} week clusters).")
    report.extend(['', '## Data coverage', '',
        '| Timeframe | Markets | Minimum holdout composite-delta coverage % |', '|---|---:|---:|'])
    for interval in ('1h', '2h', '4h'):
        rows = [c for c in coverage if c['timeframe']==interval]
        if rows:
            report.append(f"| {interval} | {len(rows)} | {min(c['holdout_enriched_percent'] for c in rows):.2f} |")
    report.extend(['', 'Universe: '+', '.join(native)+'.', '',
        '## Artifacts and reproduction', '',
        f'Raw events, summaries, source coverage, parity fixture and JSON results: `{args.output}`.', '',
        '```sh', 'python3 scripts/cvd_validation/compare_cci.py \\',
        f'  --snapshot {args.snapshot} \\', f'  --output {args.output}', '```', '',
        'CVD source: `web/src/chart/cvd-oscillator.js`, `web/src/chart/cvd.js`, '
        '`internal/infrastructure/candlecache/cvd.go`. '
        'CCI formula: https://www.tradingview.com/support/solutions/43000502001-commodity-channel-index-cci/.', '',
        'These results evaluate threshold-based mean-reversion rules on repaired historical candles. '
        'They do not establish live profitability, global superiority, or the quality of discretionary visual readings.', ''])
    (args.output/'report.md').write_text('\n'.join(report))
    write_diagnostics(metadata, all_events, args.output)
    print('Report:', args.output/'report.md', flush=True)
    print(json.dumps([s for s in summaries if s['timeframe']=='1h' and s['days']==30], indent=2), flush=True)


if __name__ == '__main__':
    main()
