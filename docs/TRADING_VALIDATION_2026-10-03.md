# Trading verification — October 3, 2026

**Report cleanup (October 3, 2026):** Generated reports, profiles, patches and audit snapshots were removed. This document preserves historical work and results; raw artifacts are no longer available. See [final verification](FINAL_VERIFICATION_2026-10-03.md).

## Scope

Executed read-only live exchange verification and the focused trading software
suites. **No order, cancellation, leverage/margin change, transfer or bot action
was submitted.** This does not constitute full live order-lifecycle acceptance.
The account owner must submit real transactions in a manual acceptance run.

## Live Python result — 13:38 PDT

The Python harness verified nine fresh Hyperliquid `/info` responses captured by
curl. Python networking was blocked by DNS access in this environment; direct
curl calls succeeded. The source mode is recorded as `captured live read-only
responses`; no mock account data was substituted. All **10 checks passed**.

| Check | Observed result |
|---|---|
| Account mode | Unified Account |
| USDC collateral | **11.64743711 USDC** |
| USDC held by orders | **0** |
| Maintenance-adjusted available collateral | **11.64743711 USDC** |
| Standard perp positions / open orders | **0 / 0** |
| xyz perp positions / open orders | **0 / 0** |
| Individual standard/xyz perp account values | 0; Unified availability is owned by spot collateral |
| User-reported fee rates | Taker 0.045%, maker 0.015%, before any additional applicable discount interpretation |
| ETH metadata/book | Active instrument, quantity precision 4 decimals; recent, positive, uncrossed book |

This snapshot covers standard and xyz markets. It does not establish that all
other builder DEXs, subaccounts, vaults or pending TWAPs are empty. Local port
5001 and a controlled browser endpoint were unreachable from these tools, so
the app's current visible values and session identity were not independently
compared with the exchange in this run.

### User-submitted trade follow-up — 13:43 PDT (historical)

The later operator log shows a ZRO fill at 13:39:20 and accepted SL/TP orders.
Fresh exchange reads independently confirm a **28.5 ZRO short**, entry **2.0357**,
at **5× cross margin**. Eight additional Python protection checks passed: both
orders are buy-side, reduce-only, each matches the full position quantity, TP
is **1.425**, SL is **2.1578**, and the SL trigger precedes the reported short
liquidation price (**2.2213659968**). Actual trigger execution remains unproven.

At this later snapshot, margin used was **11.587074 USDC**, spot total including
the current position context was **11.70445411 USDC**, and unheld USDC was only
**0.11738011**. The previous 13:38 flat-account result is historical and must not
be used as current available capital. Stop-to-entry loss is about **3.47985 USDC**
before fees/slippage, roughly 30% of the small account. This position therefore
uses nearly the whole balance and exceeds the conservative test allocation;
additional live trading was outside the conservative test allocation. The position
was subsequently closed; see the final state below.

## Final operator close and account state — 13:48 PDT

The supplied log records `/api/close-position` returning 200 at **13:47:11**
(800 ms). Fresh read-only Hyperliquid responses at **13:48:52 PDT** independently
confirm **zero standard positions/orders and zero xyz positions/orders**,
including no remaining ZRO protection orders in those venues.

Spot USDC was **0.00000111**, held USDC was zero. A ledger entry at **13:48:37**
records an outgoing USDC `send` of **11.395939** with reported fee **0.001785**.
This cash movement prevents interpreting the later nearly empty balance as
trading PnL or account drain caused by testing. The agent made no transfer or
other exchange mutation. The earlier funded snapshots above are historical.

Ctrl+C at 13:47:34 initiated server shutdown and closed the user connection.
The provided excerpt ends before `Server shutdown complete`; it does not prove
final snapshot completion or shutdown duration. The launcher PID file was absent
on inspection. The final release now handles termination during startup and
suppresses expected shutdown reconnect messages; see the [final update](FINAL_UPDATE_2026-10-03.md).

## Funding assessment

The harness uses a **$5 preserved reserve** as a conservative test assumption.
For an illustrative ETH quantity just above the documented $10 order minimum,
the captured book and lot size give about **$10.20794 notional**. At 1× this
requires roughly the same margin, plus fees, and leaves about **$1.43** before
price movement. The conservative funding-reserve check therefore **fails**.
Increasing leverage solely to fit the test is not recommended.

The illustrative entry/exit taker fees are about **$0.00919** at the reported
undiscounted rate, excluding spread, slippage, funding and PnL. This is an
estimate, not a guaranteed total cost or maximum loss. Minimum order behavior,
margin calculation and fee treatment were checked against the official
[exchange endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint),
[margining](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/margining), and
[fee documentation](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees).

## Trading software tests

| Suite | Result |
|---|---|
| Frontend trading/account/order/ticket/bot suites | **22 files / 168 tests passed** |
| Go services/exchange/signing/HTTP/account/key suites with race detection | **242 top-level tests passed**, one optional SDK exporter skipped |
| Python captured-live read-only preflight | **10 passed**, no skips/errors |
| Python captured-live ZRO protection checks | **8 passed**, no failures/errors |

Go tests used the architecture audit's socket-exclusion regex because the sandbox
denies listener creation. These results cover simulated response normalization,
wire signing, placement/modify/cancel/close, quantity rounding, protection retries,
ambiguous acceptance, account ownership, leverage/margin handling and bot lifecycle.
They do not establish actual exchange acceptance of every route, actual trigger
execution or current browser reconciliation.

The earlier operator-provided log establishes some real standard/xyz fills,
trigger acceptance, modification and position close. It also contains unresolved
schedule-cancel and leverage 500 responses; their response error messages are
still required. See the [operator follow-up](ARCHITECTURE_AUDIT_2026-10-03.md#operator-follow-up--october-3-12311317-pdt).

## Manual acceptance gates still open

Before submitting any test order, confirm the UI's public account address,
account mode, positions, open orders and available collateral against a fresh
exchange read. Keep all existing user orders/positions outside the test scope.
Set a notional, margin and fee budget that preserves the intended cash reserve;
the funded preflight failed this report's 1×/$5-reserve example, and the final
post-send balance is effectively zero.

For a user-submitted lifecycle, verify exchange order ID and actual resting/fill
state after placement, changed ID/state after modification, and absence after
cancellation. A post-only order can fill later if the market reaches it, so
placing one is not a guaranteed zero-cost test. For a filled position, verify
protection side/quantity and eventual reduce-only close, then independently check
for residual positions, orders, protection orders and fees. Do not treat a 200
response as proof of acceptance or automatically replay an ambiguous result.

TWAP, scale/bulk, trigger execution, margin withdrawal, autonomous bots, forced
reconnect during a live action and scheduled cancel firing remain untested live.
They require distinct acceptance cases and can consume additional collateral or
affect unrelated orders. The $11 account should not be treated as sufficient
funding for an exhaustive live feature run.

## Artifacts and reproduction

- [Python harness](../scripts/trading_validation/live_readonly.py) and
  [instructions](../scripts/trading_validation/README.md).
- The generated redacted verification bundle was removed during report cleanup;
  this document preserves the checked outcomes and limits.
- Raw account reads and their manifest were used from a private temporary directory
  and removed during cleanup. Wallet addresses, private keys and raw order/fill
  snapshots were excluded from the report bundle.
