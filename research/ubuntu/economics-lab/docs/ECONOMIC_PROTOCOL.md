# Economic protocol (frozen: protocols/economics_protocol_v1.json)

Net expected return = P(win) x expected win - P(loss) x expected loss - execution cost. The incumbent uses `ev_unit = 2|p_adj - 0.5| x 0.8 x sigma_8h - cost`, `cost = 2 fee(0.0005) + 2 slippage(0.0001) + spread + max(funding, 0)`.

economics@1 adds five optional parameters with bounds: `calib_slope [0.25,4]`, `calib_intercept [-0.2,0.2]`, `win_scale [0.5,2.5]`, `loss_scale [0.5,2.5]`, `cost_scale [0.5,1.5]`. Defaults (1,0,1,1,1) reproduce the incumbent exactly; absent parameters mean the incumbent. A challenger changes at most 25% of a current value per step. Hard limits (20x, no real trading, default OBSERVE_ONLY, primary portfolio untouched) and promotion floors (100 matched opportunities, 16 prospective weeks) are refused at load if weakened, and the first accepted protocol digest is recorded: a later change is refused.
