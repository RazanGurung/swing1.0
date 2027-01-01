# Decision protocol (frozen: `fusion-protocol-v1`)

One decision per (portfolio, asset, 4h slot). The slot is derived from the clock (`now // 4h - 1`); Fusion never considers an older slot, so downtime never
produces backdated trades. A decision is PROSPECTIVE_SHADOW only when made within 30 minutes of the forecast issuance; later ones are still real-time paper trades
but are excluded from prospective statistics.

The 22 stages, always all recorded (unreached stages are marked NOT_REACHED): decision identity; causality and eligibility; Central context; model forecasts;
rehabilitation eligibility; regime context; correlation adjustment; weighting; forecast fusion; disagreement and uncertainty; knowledge check; market
evidence; expected value; no-trade assessment; risk-engine context; capital and drawdown; portfolio exposure; leverage alternatives; leverage selection; entry plan;
exit policy and thesis; final record (hash).

Rules:

* **Unknown is not neutral.** An unavailable, stale, invalid, future-dated or mismatched input is recorded with an explicit fallback. An unknown regime is an
  abstention, never "sideways"; a regime-free fallback is recorded.
* **Rejected models carry zero influence.** Rehabilitation levels scale model influence; REJECTED is zero.
* **Correlated members are not double counted.** Pairwise prior and learned correlation shrink duplicated influence.
* **Leverage** is chosen from the whole 0x..20x action space by risk-adjusted expected value net of fees, funding, stop risk and liquidation probability (reflection
  principle). Confidence is never mapped to leverage. The risk engine can only lower the cap or raise the hurdle.
* **Entry** may be immediate, delayed, reduced or staged; **exit** is one of the approved policies (`central`, `risk_budget`, `hybrid`). Every position keeps the thesis
  and exit policy it was opened with.
* **No trade** is chosen when the net expected value does not clear the hurdle, evidence is insufficient, the drawdown guard pauses trading, or capital is exhausted.
* Missing evidence stays unresolved; it is never replaced by a zero.
