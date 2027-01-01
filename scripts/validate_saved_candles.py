#!/usr/bin/env python3
"""Check the persisted streaming snapshot without changing or repairing it."""
import argparse
import gzip
import hashlib
import json
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path


def validate(path):
    report = {'status': 'running', 'series': 0, 'candles': 0, 'errors': [],
              'errorCount': 0, 'observedGaps': 0, 'gapSeries': [],
              'scope': 'Saved-data structure and arithmetic; does not prove agreement with current exchange data.'}

    def error(message):
        report['errorCount'] += 1
        if len(report['errors']) < 30:
            report['errors'].append(message)

    try:
        # Hash and decode the same open inode even if the live server replaces the path.
        with Path(path).open('rb') as raw:
            digest = hashlib.sha256()
            for chunk in iter(lambda: raw.read(1048576), b''):
                digest.update(chunk)
            report['sha256'] = digest.hexdigest()
            raw.seek(0)
            with gzip.open(raw, 'rt') as stream:
                header = json.loads(next(stream))
                if header.get('version') not in (1, 2):
                    raise ValueError('Unsupported snapshot version')
                report['version'] = header['version']
                report['savedAtMs'] = header.get('savedAtMs')
                report['ageMs'] = int(time.time() * 1000) - int(header['savedAtMs'])
                identities = set()
                for line in stream:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    identity = (row.get('coin'), row.get('interval'))
                    report['series'] += 1
                    if not all(isinstance(k, str) and k for k in identity) or identity in identities:
                        error(f'Invalid or duplicate series identity: {identity}')
                    identities.add(identity)
                    if header['version'] == 2:
                        count = len(row.get('t', []))
                        if any(len(row.get(key, [])) != count for key in ('o', 'h', 'l', 'c', 'v', 'n')):
                            error(f'{identity}: mismatched column lengths')
                            continue
                        if row.get('T') and len(row['T']) != count:
                            error(f'{identity}: mismatched close-time column')
                            continue
                        candles = ({key: row[key][i] for key in ('t', 'o', 'h', 'l', 'c', 'v', 'n')}
                                   | ({'T': row['T'][i]} if row.get('T') else {}) for i in range(count))
                    else:
                        candles = iter(row.get('candles', []))
                    previous = None
                    gaps = 0
                    width = {'1m': 60000, '5m': 300000, '15m': 900000, '30m': 1800000,
                             '1h': 3600000, '2h': 7200000, '4h': 14400000,
                             '8h': 28800000, '1d': 86400000, '1w': 604800000}.get(identity[1])
                    for index, candle in enumerate(candles):
                        report['candles'] += 1
                        try:
                            opened = candle['t']
                            if isinstance(opened, bool) or not isinstance(opened, int) or opened <= 0:
                                raise ValueError('invalid open timestamp')
                            if previous is not None and opened <= previous:
                                raise ValueError('duplicate or out-of-order timestamp')
                            if width and previous is not None and opened - previous > width:
                                report['observedGaps'] += 1
                                gaps += 1
                            previous = opened
                            if 'T' in candle and candle['T'] < opened:
                                raise ValueError('close timestamp precedes open')
                            o, h, low, c, volume = (Decimal(str(candle[key])) for key in ('o', 'h', 'l', 'c', 'v'))
                            if not all(n.is_finite() for n in (o, h, low, c, volume)):
                                raise ValueError('nonfinite OHLC/volume')
                            if min(o, h, low, c) <= 0 or not low <= min(o, c) <= max(o, c) <= h:
                                raise ValueError('invalid OHLC range')
                            trades = candle.get('n', 0)
                            if volume < 0 or isinstance(trades, bool) or not isinstance(trades, int) or trades < 0:
                                raise ValueError('invalid volume/trade count')
                        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
                            error(f'{identity} candle {index}: {exc}')
                    if gaps:
                        report['gapSeries'].append({'coin': identity[0], 'interval': identity[1], 'gaps': gaps})
    except Exception as exc:
        error(f'Snapshot decode failed: {exc}')
    if report['series'] == 0 or report['candles'] == 0:
        error('Snapshot contains no usable candles')
    report['status'] = 'passed' if not report['errorCount'] else 'failed'
    report['gapQualification'] = 'Gaps are observations: closed market sessions and unavailable history are not classified as corrupt data.'
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', default='data/candle-snapshot.json.gz')
    parser.add_argument('--report', required=True)
    args = parser.parse_args()
    result = validate(args.snapshot)
    output = Path(args.report)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['status'] == 'passed' else 1)
