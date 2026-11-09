# Live read-only trading preflight

`live_readonly.py` validates real Hyperliquid account and market responses. It
uses only documented read types at `https://api.hyperliquid.xyz/info`. It does
not accept private keys, sign actions, place/cancel orders, change leverage,
transfer funds, or call `/exchange`.

From the repository root, using your **public** account address:

```sh
python3 scripts/trading_validation/live_readonly.py \
  --address YOUR_PUBLIC_0x_ADDRESS \
  --report /tmp/pez-readonly-report.json
```

No additional Python packages are needed. Tests cover account mode, USDC holds
and maintenance-adjusted availability, absence of existing standard/xyz exposure
and orders, timestamps, fee rates, instrument metadata and order-book consistency.
If the account has an existing position/order, the flat-account precondition
fails and the script leaves it untouched.

The report also calculates an illustrative minimum-size ETH notional rounded to
the live quantity step. Its default `$5` reserve and `1×` margin calculation are
conservative test assumptions. A failed funding-reserve assessment is separate
from protocol test success. Fee estimates exclude PnL, funding, spread and
slippage; passing this check does not guarantee execution or a loss limit.

## Captured live responses

When the execution environment permits curl but blocks Python networking, collect
the nine read specifications in `requests_for(address)` through approved
read-only curl calls. Save each response as `<name>.json` plus
`capture-manifest.json` containing:

- `accountSha256`: SHA-256 of the lowercase public address.
- `reads`: one entry per read name with its exact `request`, response-file
  `sha256`, and `capturedAtUnixSeconds` acquisition timestamp.

Use a private temporary directory; account/order snapshots need not be committed.
The script validates the manifest and freshness (maximum age 300 seconds) before
testing the captured responses. Account and book exchange timestamps are also
checked independently. This mode verifies captured live reads; it is not a
direct Python network execution test.

```sh
python3 scripts/trading_validation/live_readonly.py \
  --address YOUR_PUBLIC_0x_ADDRESS \
  --snapshots /tmp/pez-private-readonly-captures \
  --report /tmp/pez-readonly-report.json
```

## Interpretation

Neither mode tests live order submission, fill/trigger execution, cancellation,
leverage changes, browser updates, or bot operation. Existing Go/frontend suites
cover those software paths with simulated exchange responses. Any real
transactions in a manual acceptance run must be submitted by the account owner.
See [the October 3 results](../../docs/TRADING_VALIDATION_2026-10-03.md) and the
[live validation runbook](../../docs/LIVE_VALIDATION_RUNBOOK.md).
