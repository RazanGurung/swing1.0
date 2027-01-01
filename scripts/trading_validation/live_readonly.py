#!/usr/bin/env python3
"""Validate live account/market preconditions using only Hyperliquid /info.

Does not accept keys, sign actions, submit orders, transfer funds, change
leverage, or connect to /exchange. Snapshot mode validates explicitly captured
live reads when Python's network access is unavailable.
"""
import argparse
import hashlib
import json
import re
import sys
import time
import unittest
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

INFO_URL = 'https://api.hyperliquid.xyz/info'
READ_TYPES = frozenset({
    'clearinghouseState', 'spotClearinghouseState', 'frontendOpenOrders',
    'userFees', 'userAbstraction', 'meta', 'l2Book',
})


def requests_for(address):
    return {
        'standard-account': {'type': 'clearinghouseState', 'user': address},
        'xyz-account': {'type': 'clearinghouseState', 'user': address, 'dex': 'xyz'},
        'spot-account': {'type': 'spotClearinghouseState', 'user': address},
        'standard-orders': {'type': 'frontendOpenOrders', 'user': address},
        'xyz-orders': {'type': 'frontendOpenOrders', 'user': address, 'dex': 'xyz'},
        'fees': {'type': 'userFees', 'user': address},
        'account-mode': {'type': 'userAbstraction', 'user': address},
        'meta': {'type': 'meta'},
        'book': {'type': 'l2Book', 'coin': 'ETH'},
    }


def decimal(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError('Non-finite numeric value')
    return result


def read_info(payload):
    if payload.get('type') not in READ_TYPES:
        raise ValueError('Request is outside the read-only allowlist')
    request = urllib.request.Request(
        INFO_URL, data=json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json'}, method='POST',
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def account_hash(address):
    return hashlib.sha256(address.lower().encode()).hexdigest()


def acquire(args):
    specifications = requests_for(args.address)
    if args.snapshots:
        root = Path(args.snapshots)
        manifest = json.loads((root / 'capture-manifest.json').read_text())
        if manifest['accountSha256'] != account_hash(args.address):
            raise ValueError('Snapshots belong to a different account')
        for name, specification in specifications.items():
            entry = manifest['reads'][name]
            if entry['request'] != specification:
                raise ValueError(f'{name}: mismatched read specification')
            age = time.time() - entry['capturedAtUnixSeconds']
            if not -5 <= age <= args.max_age_seconds:
                raise ValueError(f'{name}: snapshot age {age:.1f}s exceeds the capture limit')
            data = (root / f'{name}.json').read_bytes()
            if hashlib.sha256(data).hexdigest() != entry['sha256']:
                raise ValueError(f'{name}: capture fingerprint changed')
        return {name: json.loads((root / f'{name}.json').read_text())
                for name in specifications}, 'captured live read-only responses'
    return {name: read_info(payload) for name, payload in specifications.items()}, 'direct live /info'


def build_checks(data, args):
    class LiveReadOnlyChecks(unittest.TestCase):
        def test_account_mode_is_recognized(self):
            self.assertIn(data['account-mode'], {
                'unifiedAccount', 'portfolioMargin', 'disabled', 'default', 'dexAbstraction',
            })

        def test_usdc_balance_is_finite_and_unencumbered(self):
            usdc = next(x for x in data['spot-account']['balances'] if x.get('token') == 0)
            total, hold = decimal(usdc['total']), decimal(usdc['hold'])
            self.assertGreaterEqual(total, 0)
            self.assertGreaterEqual(hold, 0)
            self.assertLessEqual(hold, total)

        def test_unified_collateral_has_maintenance_coverage(self):
            if data['account-mode'] not in {'unifiedAccount', 'portfolioMargin'}:
                self.skipTest('Spot collateral does not own available in this account mode')
            available = dict(data['spot-account']['tokenToAvailableAfterMaintenance'])[0]
            self.assertGreaterEqual(decimal(available), 0)
            # Maintenance availability may exceed total-minus-hold with an
            # open position. The summary conservatively takes their minimum.

        def test_standard_market_has_no_existing_exposure(self):
            for position in data['standard-account']['assetPositions']:
                self.assertEqual(decimal(position['position']['szi']), 0,
                                 'Existing position means a flat-account test precondition is unmet')

        def test_xyz_market_has_no_existing_exposure(self):
            for position in data['xyz-account']['assetPositions']:
                self.assertEqual(decimal(position['position']['szi']), 0,
                                 'Existing xyz position means a flat-account test precondition is unmet')

        def test_standard_market_has_no_resting_orders(self):
            self.assertEqual(data['standard-orders'], [], 'Existing orders must remain untouched')

        def test_xyz_market_has_no_resting_orders(self):
            self.assertEqual(data['xyz-orders'], [], 'Existing xyz orders must remain untouched')

        def test_account_responses_are_recent(self):
            now = time.time() * 1000
            for name in ['standard-account', 'xyz-account']:
                age = now - data[name]['time']
                self.assertGreaterEqual(age, -5000)
                self.assertLessEqual(age, args.max_age_seconds * 1000)

        def test_live_fee_rates_are_valid(self):
            for field in ['userCrossRate', 'userAddRate']:
                rate = decimal(data['fees'][field])
                self.assertGreaterEqual(rate, Decimal('-0.01') if field == 'userAddRate' else 0)
                self.assertLess(rate, Decimal('0.01'))

        def test_market_metadata_and_book_are_consistent(self):
            market = next(x for x in data['meta']['universe'] if x['name'] == 'ETH')
            self.assertFalse(market.get('isDelisted', False))
            self.assertIsInstance(market['szDecimals'], int)
            self.assertGreaterEqual(market['szDecimals'], 0)
            self.assertGreaterEqual(market['maxLeverage'], 1)
            book = data['book']
            self.assertEqual(book['coin'], 'ETH')
            bid, ask = book['levels'][0][0], book['levels'][1][0]
            self.assertGreater(decimal(bid['px']), 0)
            self.assertLessEqual(decimal(bid['px']), decimal(ask['px']))
            self.assertGreater(decimal(bid['sz']), 0)
            self.assertGreater(decimal(ask['sz']), 0)
            age = time.time() * 1000 - book['time']
            self.assertGreaterEqual(age, -5000)
            self.assertLessEqual(age, args.max_age_seconds * 1000)

    return unittest.defaultTestLoader.loadTestsFromTestCase(LiveReadOnlyChecks)


def funding_summary(data, reserve):
    mode = data['account-mode']
    usdc = next(x for x in data['spot-account']['balances'] if x.get('token') == 0)
    spot_free = decimal(usdc['total']) - decimal(usdc['hold'])
    maintenance_available = decimal(dict(data['spot-account']['tokenToAvailableAfterMaintenance'])[0])
    available = min(spot_free, maintenance_available) if mode in {
        'unifiedAccount', 'portfolioMargin'
    } else decimal(data['standard-account']['withdrawable'])
    market = next(x for x in data['meta']['universe'] if x['name'] == 'ETH')
    ask = decimal(data['book']['levels'][1][0]['px'])
    lot = Decimal(1).scaleb(-market['szDecimals'])
    # A $0.10 illustrative buffer above the documented $10 minimum, rounded
    # upward only for this dry calculation. No actionable order is submitted.
    quantity = (Decimal('10.10') / ask / lot).to_integral_value(rounding=ROUND_CEILING) * lot
    notional = quantity * ask
    fee_rate = max(decimal(data['fees']['userCrossRate']), decimal(data['fees']['userAddRate']))
    roundtrip_fee = notional * fee_rate * 2
    budget = max(Decimal(0), available - reserve)
    return {
        'accountMode': mode, 'spotUsdc': str(decimal(usdc['total'])),
        'availableUsdc': str(available), 'preservedReserveUsdc': str(reserve),
        'illustrativeOneTimesMarginUsdc': str(notional),
        'illustrativeRoundTripFeeBeforeDiscountsUsdc': str(roundtrip_fee),
        'oneTimesFitsReserveBeforeSpreadOrPnl': notional + roundtrip_fee <= budget,
        'assessment': 'Dry calculation; fees, spread and PnL cannot guarantee a loss cap. '
                      'No leverage increase is recommended to make a test fit.',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--address', required=True, help='Public account address only')
    parser.add_argument('--snapshots', help='Fresh curl captures with capture-manifest.json')
    parser.add_argument('--max-age-seconds', type=int, default=300)
    parser.add_argument('--reserve-usdc', type=Decimal, default=Decimal('5'))
    parser.add_argument('--report', help='Save a redacted summary; no private key is needed')
    args = parser.parse_args()
    if not re.fullmatch(r'0x[0-9a-fA-F]{40}', args.address):
        parser.error('address must be a 42-character public hexadecimal address')
    if args.max_age_seconds <= 0 or not args.reserve_usdc.is_finite() or args.reserve_usdc < 0:
        parser.error('capture age must be positive and reserve finite/nonnegative')
    try:
        data, source = acquire(args)
        result = unittest.TextTestRunner(verbosity=2).run(build_checks(data, args))
        report = {
            'timestampUtc': datetime.now(timezone.utc).isoformat(), 'source': source,
            'scope': 'Live read-only preflight; no order submission or fill lifecycle test',
            'reads': len(requests_for(args.address)), 'testsRun': result.testsRun,
            'failures': len(result.failures), 'errors': len(result.errors),
            'skipped': len(result.skipped), 'exchangeMutations': 0,
            'funding': funding_summary(data, args.reserve_usdc),
        }
    except Exception as error:
        print(f'Read-only verification could not complete: {error}', file=sys.stderr)
        return 2
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
