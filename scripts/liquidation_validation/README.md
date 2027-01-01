# Liquidation Clusters Indicator Validation & Audit Harness

Mathematical specification, reference verification model, and differential validation suite for the **On-Chart Liquidation Clusters** indicator (`web/src/chart/liquidation-clusters.js`).

Stdlib-only Python 3.9+ — zero external dependencies.

**Repository-wide source contract:** Bybit is strictly for liquidations and
liquidation-related processing. It may supply recorded/displayed liquidation
events, activity aggregates and liquidation-specific context, never general
prices, candles, books, trade/whale flow, CVD, volume profiles, funding,
positions or execution inputs. Symbol discovery/diagnostics support only this
feed. Preserve event venue, price kind and scale comparability; a bankruptcy
price is not an observed Hyperliquid execution price. See
[the architecture boundary](../../docs/ARCHITECTURE.md#bybit-source-boundary)
and [the open scanner findings](../../docs/SCANNER_DEEP_AUDIT_2026-10-13.md).

---

## 1. Dual-Engine Microstructural Architecture

The Liquidation Clusters indicator visualizes estimated resting stop pools,
potential leverage liquidation areas and reported liquidation events directly
on the main chart canvas. An event's price coordinate retains its source
meaning; Bybit's bankruptcy coordinate is not a Hyperliquid trade price:

1. **Market Structure & Volume Accumulation Engine (Deterministic & Cold-Start Safe):**
   - Identifies structural swing extremes (pivot highs/lows) representing resting stop pools:
     - **Buy-Side Liquidity (BSL) / Short Stops:** Above market resistance.
     - **Sell-Side Liquidity (SSL) / Long Stops:** Below market support.
   - Computes structural leverage liquidation bands ($50\times$, $25\times$, $10\times$) originating from high-volume accumulation nodes ($\text{notional} \ge 1.1\times \overline{\text{notional}}$).
   - Tracks liquidity clearance / sweeps across historical and live tick wicks.
2. **Reported Liquidation Engine:**
   - Buffers reported Bybit liquidation events and Hyperliquid HyperCore liquidation fills.
   - Merges event coordinates with $1.0\times$ weighting into nearest price clusters. Bybit coordinates retain bankruptcy-price provenance; confirming a liquidation event does not confirm execution at that coordinate.
3. **Spatial Density Aggregator:**
   - Clusters candidates within adaptive price tolerance $\epsilon \in [0.15\%, 0.80\%]$ (default $0.30\%$).
   - Applies microstructural marginal saturation: subsequent estimated turnover adds at $0.70\times$ (below $\$50\text{M}$) or $0.35\times$ (above $\$50\text{M}$), preventing runaway notional explosion while honoring confirmed prints at $100\%$.
4. **Balanced Ladder Selector:**
   - Enforces a 5-cluster resistance ladder above market price and a 5-cluster support ladder below market price.
   - Guarantees leverage tier diversity (prioritizes top structural pool / confirmed print, nearest $50\times$, nearest $25\times$, followed by highest notional).
5. **Cumulative Liquidity Heatmap Profile:**
   - Projects horizontal thermal gradient bars in the right chart margin radiating away from current market price.
   - Quantifies running cumulative notional $\sum \text{Notional}$ and buyer/seller liquidity imbalance.

---

## 2. Core Mathematical Specifications

### A. Leverage Liquidation Distance & Maintenance Margin

In linear perpetual contracts (Hyperliquid USD, Bybit USDT, Binance USDⓈ-M), liquidation price occurs when trader equity equals the exchange maintenance margin requirement ($MMR$):

$$\text{Loss} = \left(\frac{1}{L} - MMR\right) \times P_{\text{entry}}$$

The distance percentages $\delta_L$ are calibrated to actual crypto exchange risk limits:

| Leverage Tier $L$ | Distance $\delta_L$ | Initial Margin $1/L$ | Effective $MMR$ | Capital Distribution Share |
|---|---|---|---|---|
| **$50\times$** | $1.80\%$ ($0.018$) | $2.00\%$ | $0.20\%$ | $15\%$ |
| **$25\times$** | $3.80\%$ ($0.038$) | $4.00\%$ | $0.20\%$ | $30\%$ |
| **$10\times$** | $9.50\%$ ($0.095$) | $10.00\%$ | $0.50\%$ | $55\%$ |

Fallback for arbitrary tiers $L$:

$$\delta_L = \frac{0.90}{L}, \quad \text{Share}_L = \frac{0.90}{L}$$

Liquidation price coordinates:
- **Long Positions (opened at volume node):**
  $$P_{\text{liq}}^{\text{long}} = P_{\text{entry}} \times (1 - \delta_L) \quad (P_{\text{liq}}^{\text{long}} < P_{\text{current}})$$
- **Short Positions (opened at volume node):**
  $$P_{\text{liq}}^{\text{short}} = P_{\text{entry}} \times (1 + \delta_L) \quad (P_{\text{liq}}^{\text{short}} > P_{\text{current}})$$

### B. Exponential Open Interest Half-Life Time Decay

Open interest from historical volume nodes naturally turns over as market participants close, hedge, or roll positions. The resting inventory decays exponentially according to a $72\text{-hour}$ half-life ($t_{1/2} = 259,200\text{ seconds}$), bounded by an asymptotic floor of $0.05$ ($5\%$):

$$\lambda = \frac{\ln(2)}{t_{1/2}} \approx \frac{0.69315}{259200} \approx 2.674 \times 10^{-6}\text{ s}^{-1}$$

$$\text{Decay}(\Delta t) = \max\left(0.05, \, \min\left(1.0, \, \exp\left(-\lambda \cdot \Delta t\right)\right)\right), \quad \Delta t = t_{\text{ref}} - t_{\text{bar}}$$

Base candidate open interest:
$$\text{BaseOI} = \left(\frac{\text{BarNotional}}{\text{DurationRatio}}\right) \times \text{TURNOVER\_TO\_OI\_RATIO} \times \text{Decay}(\Delta t)$$
$$\text{TURNOVER\_TO\_OI\_RATIO} = 0.05 \quad (5\%)$$

### C. Mitigation & Sweep Clearance Boundary Mathematics

A structural swing extreme or resting liquidation pool established in candle $i$ can only be mitigated or swept by **subsequent** price action occurring **after** candle $i$ has closed:

$$\text{Sweep Condition (High)}: \exists \, k \text{ such that } t_k \ge t_{\text{bar}} + \Delta t_{\text{bar}} \land H_k \ge P_{\text{target}}$$
$$\text{Sweep Condition (Low)}: \exists \, k \text{ such that } t_k \ge t_{\text{bar}} + \Delta t_{\text{bar}} \land L_k \le P_{\text{target}}$$

Sub-candles within the establishing bar $[t_{\text{bar}}, t_{\text{bar}} + \Delta t_{\text{bar}})$ are strictly excluded from self-sweeping, eliminating false self-clearance when resampling lower-timeframe candles into canonical 2-hour buckets.

### D. Spatial Density Clustering & Marginal Rate Saturation

Candidates with matching side and matching clearance state are clustered when:

$$\frac{|P_{\text{cluster}} - P_{\text{candidate}}|}{P_{\text{cluster}}} \le \text{groupingTolerance}$$

Center-of-mass weighted price:
$$P_{\text{cluster}}^{\text{new}} = \frac{P_{\text{cluster}} \times N_{\text{cluster}} + P_{\text{candidate}} \times \Delta N}{N_{\text{cluster}} + \Delta N}$$

Marginal notional multiplier:
$$\Delta N = N_{\text{candidate}} \times \mu$$
$$\mu = \begin{cases} 1.0 & \text{if confirmed or swing pool} \\ 0.70 & \text{if estimated and } N_{\text{cluster}} \le \$50\text{M} \\ 0.35 & \text{if estimated and } N_{\text{cluster}} > \$50\text{M} \end{cases}$$

Highest leverage tier is strictly preserved:
$$\text{Tier}_{\text{cluster}}^{\text{new}} = \max\left(\text{Tier}_{\text{cluster}}, \, \text{Tier}_{\text{candidate}}\right)$$

---

## 3. Test Suite & Verification Results

The Python validation harness includes **16 deterministic unit tests** and differential testing against the JavaScript production engine:

```sh
# Run all unit tests
python3 -m unittest discover -s scripts/liquidation_validation -p "test_*.py" -v

# Run the complete automated multi-scenario audit runner
python3 scripts/liquidation_validation/run_audit.py
```

### Verified Acceptance Criteria

1. **Exact Parity with JavaScript Engine (`test_python_js_exact_parity`):**
   - Direct subprocess execution against `web/src/chart/liquidation-clusters.js` via Node.js.
   - Price identity $\le 10^{-4}$, notional identity $< \$1.00$, exact match across side, cleared, and leverage tiers.
2. **Cross-Timeframe Invariance (`run_cross_timeframe_audit`):**
   - $100.0\%$ identity ($7/7$ clusters identical) between raw 15m candles dynamically resampled to 2h vs raw 2h candles.
   - Bar-end-time sweep bounds prevent lower-timeframe sub-bars from falsely self-clearing their parent bucket.
3. **Notional Realism & Bounds (`run_notional_realism_audit`):**
   - Tested across 80 synthetic BTC bars ($\$85\text{k}$).
   - All notionals strictly within realistic institutional derivatives scale ($\$1.7\text{M} \dots \$24\text{M}$).
   - Zero runaway values, zero negative values.
4. **Directional Isolation & Ladder Balancing (`test_balanced_ladder_diversity`):**
   - $100\%$ of active shorts sit at or above current market price ($P \ge P_{\text{cur}} \times 0.9995$).
   - $100\%$ of active longs sit at or below current market price ($P \le P_{\text{cur}} \times 1.0005$).
   - Diversity guarantee ensures nearest $50\times$ and $25\times$ levels are never starved out by structural $10\times$ volume.
5. **Live Production Empirical Invariants (BTC ~$84.3k Session):**
   - Verified monotonic cumulative heatmap profile ($\sum \text{Notional}$ strictly non-decreasing radiating outward from market price).
   - Dynamic 2D cloud inception pinned to historical swing points with swept levels cleanly terminating at crossing bars.
   - Vertical anti-collision spacing separating tightly packed levels (e.g. dual $50\times$ tiers at $\$83\text{k}$) with zero text overlap.
   - Vertical price scale autoscale remains 100% governed by native price candles (`autoscaleInfo() => null`).
