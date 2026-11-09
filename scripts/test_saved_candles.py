import gzip
import json
import tempfile
import unittest
from pathlib import Path
from scripts.validate_saved_candles import validate


class SavedCandlesTests(unittest.TestCase):
    def snapshot(self, row):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / 'candles.gz'
        with gzip.open(path, 'wt') as output:
            output.write(json.dumps({'version': 2, 'savedAtMs': 1791436182433}) + '\n')
            output.write(json.dumps(row) + '\n')
        return path

    def row(self):
        return {'coin': 'BTC', 'interval': '1m', 't': [60000, 120000],
                'o': ['1.000000000000000001'] * 2, 'h': ['1.000000000000000003'] * 2,
                'l': ['1.000000000000000000'] * 2, 'c': ['1.000000000000000002'] * 2,
                'v': ['0', '1'], 'n': [0, 1]}

    def test_streaming_columnar_snapshot_preserves_exact_decimal_ranges(self):
        result = validate(self.snapshot(self.row()))
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['candles'], 2)

    def test_duplicate_and_reordered_timestamps_are_rejected(self):
        row = self.row()
        for second in (60000, 30000):
            row['t'][1] = second
            self.assertEqual(validate(self.snapshot(row))['status'], 'failed')

    def test_nonfinite_price_and_impossible_ohlc_are_rejected(self):
        for high in ('NaN', '0.5'):
            row = self.row()
            row['h'][0] = high
            self.assertEqual(validate(self.snapshot(row))['status'], 'failed')

    def test_truncated_column_cannot_be_certified_as_an_empty_pass(self):
        row = self.row()
        row['c'].pop()
        result = validate(self.snapshot(row))
        self.assertEqual(result['status'], 'failed')
        self.assertGreater(result['errorCount'], 0)
