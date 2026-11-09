# Scanner operator screenshot review — October 15, 2026

The operator reported running on `127.0.0.1:5001` and supplied screenshots at
19:56:50 and 20:00:02 PDT. The BTC and MU readings are internally consistent
with the current implementation and demonstrate the real-time operation of both
non-directional consolidation gating and symmetric short-side archetypes. The
following checks reproduce the displayed arithmetic and explain the evidence labels.

---

## 1. BTC: High Turnover Consolidation & Whale Position Flip (19:56:50 PDT)

At 19:56, BTC trades at **$82,051**, with a **+0.67% 24h** price change. It is
classified as **`NO BIAS WATCH • HIGH TURNOVER`** with intensity **62 / 100**.

### 1.1 Non-Directional Stance & Guidance
- **Auction Context:** Price is consolidating tightly (+0.67%) with high turnover:
  24h volume of **$3.01B** against **$3.41B open interest** produces a **1.06x turnover/OI** ratio.
- **Taker Order Flow:** The active taker sample shows **$856.74k buys vs. $886.43k sells** (balanced, 49% buy / 51% sell across 429 trades).
- **Structure:** Price is trapped beneath Monthly Value Area Low (**VAL $82,126**) and
  Monthly/Quarterly Anchored VWAP (**$83,487**, price −1.7%).
- **Classification:** The scanner correctly assigns **`NO BIAS`** and **`WATCH`**, outputting:
  > *"Watch for a directional move; volatility contraction is unconfirmed. SIGNAL: Turnover - +0.7% net"*
  The engine resists forcing a premature long or short bias on high volume when order flow is balanced and price remains in consolidation.

### 1.2 Whale Position Flip & Mathematical Reproduction
Under `LIVE SIGNALS` and `SAMPLED WALLET EXPOSURE`:
- Tracked wallet `0x44d6...4697` flipped signed size from **`-2.20338 BTC`** to **`+2.06571 BTC`**.
- **Dollar Arithmetic:**
  - Short reduction: $2.20338 \times \$82,051 = \mathbf{\$180,789.53}$ (matches displayed `Short -$180.80k`).
  - Long addition: $2.06571 \times \$82,051 = \mathbf{\$169,493.57}$ (matches displayed `Long +$169.50k`).
- **Telemetry Indicators:**
  - `Opened / Closed / Flipped` displays **`0 / 0 / 1`**, correctly recognizing a single position reversal from net short to net long.
  - Position reductions are strictly attributed to `Short -$180.80k` rather than misattributed as a long addition.
  - `Sampled wallet positions: LONG +$169.50k (1) / 3 sampled wallets • 7s old`.

### 1.3 Sub-Factor Scoring (Intensity 62)
| Factor | Score | Context / Input |
|---|---:|---|
| **News** | 80 | 2 relevant stories; catalyst *"10-Year Yield Falls and Bitcoin Bounces Back"* |
| **CVD** | 75 | 90D oscillator −0.335; weekly CVD flipped to +670.07 vs. −5.94k prev; WoW price −2.00% (**Weekly bull divergence candidate**) |
| **Large trades** | 55 | $123.89k buys vs. $100.72k sells (balanced) |
| **Volume** | 52 | $3.01B volume, $3.41B OI (1.06x turnover) |
| **Volume profile** | 17 | Price $82,051 below Monthly VAL $82,126 & POC $83,819 |
| **VWAP** | 9 | Price −1.7% below Monthly/Quarterly AVWAP $83,487 |

---

## 2. MU: Short Candidate Testing Overhead VWAP Resistance (20:00:02 PDT)

At 20:00, MU (Micron Technology perp) trades at **$921.44**, up **+3.64% 24h**.
It is classified as a top-tier **`SHORT CANDIDATE • VWAP RESIST`** with intensity **88 / 100**.

### 2.1 Short Directional Hypothesis
- **Macro Trend:** MU is down **−11.28% WoW**, with an aligned bearish weekly CVD trend
  (**−6.47k** expanding from **−3.84k**) and a negative 90D oscillator (**−0.335**).
- **Intraday Relief Bounce:** A +3.64% intraday move (66% from low) brings price directly
  into a cluster of declining VWAP resistance:
  - Weekly AVWAP: **$933.18** (price −1.3% below)
  - 7D rolling VWAP: **$941.72** (price −2.2% below)
  - Monthly VAL: **$976.08** (price −5.6% below)
  - Monthly/Quarterly AVWAP: **$1,006.70** (price −8.5% below)
- **Taker Order Flow:** Seller dominated (**$10.80k buys vs. $15.25k sells**).
- **Guidance:**
  > *"Watch for rejection at VWAP resistance or a confirmed reclaim. SIGNAL: AVWAP High resist"*
  This validates auction theory: counter-trend bounces in strong downtrends into declining VWAP bands offer asymmetric short-side location unless reclaimed.

### 2.2 Telemetry & Graceful Fallbacks (Equity Perps vs. Crypto)
- Equity perps do not track on-chain clearinghouse wallets. The system gracefully reports:
  - `Sampled wallet positions: UNAVAILABLE • 0/0 sampled wallets`
  - `Exposure coverage: 0/0 wallets • UNAVAILABLE`
- The composite scoring engine operates cleanly without NaNs, errors, or score corruption,
  evaluating VWAP (85), News (80), Volume Profile (70), Volume (53), Session Gap (50), CVD (47),
  and Price Extension (35) while maintaining JEV at neutral (`HOLD • 51% conviction`).

---

## 3. UI Partitioning & Evidence Hierarchy

Across both screenshots, the scanner cleanly maintains its two-tiered display hierarchy:
1. **Directional Setups (`POTENTIAL PLAY` / `CANDIDATE`):** Prioritized at the top of the board.
   Displays actionable short archetypes (`MU` 88, `ZEC` 79, `GOOGL` 71, `META` 65, `SUI` 62)
   and long archetypes (`WTI` 80, `NEAR` 72, `GOLD` 65, `TAO` 64, `XRP` 60).
2. **Neutral Watchlist (`NO BIAS WATCH` / Friction Warnings):**
   Grouped beneath candidates. Non-directional high-turnover and session-gap tokens
   (`SKHX`, `SKHY`, `CRCL`, `DRAM`, `SNDK`, `TSLA`, `SPACEX`) are kept distinct from directional plays.
3. **`MIXED` Conflict Warnings:** Tickers with opposing higher-timeframe order flow
   (e.g., `ZRO` +16.9% recovery flagged with `MIXED: opposing weekly CVD bear divergence`)
   alert the operator that intraday price momentum is fighting institutional delta.
