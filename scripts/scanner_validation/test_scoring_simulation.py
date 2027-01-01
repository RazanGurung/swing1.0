"""Deterministic scenarios and invariants for scoring, not profitability tests."""
import copy
import json
import math
from pathlib import Path
import random
import subprocess
import unittest

import scanner_model as model

ROOT = Path(model.__file__).resolve().parents[2]
SEED = 20261008
NOW = 1_800_000_000_000
KEYS = {
    "coin": "coin", "change24h": "change_24h", "currentPx": "current_px",
    "markPx": "mark_px", "dayNtlVlm": "day_ntl_vlm", "oi": "oi",
    "funding": "funding", "ath": "ath", "atl": "atl", "vwap": "vwap",
    "vwapBands": "vwap_bands", "activeIndicators": "active_indicators",
    "liquidations": "liquidations", "cvdValue": "cvd_value",
    "flowEntry": "flow_entry", "whaleFlowEntry": "whale_flow_entry",
    "newsItems": "news_items", "activeJevSignal": "active_jev_signal",
    "activeCopilotSignal": "active_copilot_signal",
    "mispricingDeviation": "mispricing_deviation", "monthlyVp": "monthly_vp",
    "quarterlyVp": "quarterly_vp", "weeklyCvd": "weekly_cvd", "now": "now_ms",
}
SCORE_KEYS = ("score", "extScore", "liqScore", "volScore", "fundScore", "vwapScore",
              "cvdScore", "whaleScore", "newsScore", "vpScore", "poolScore")
DECISION_KEYS = ("archetype", "letterGrade", "triggerTag", "setupDirection",
                 "setupEvidence", "tacticalGuidance")


def classify(case):
    return model.classify_opportunity(**{KEYS[k]: v for k, v in case.items()})


def node_results(payload, mode):
    script = """
import fs from 'node:fs';
const scanner = await import(process.argv[1]);
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const mode = process.argv[2];
const results = input.map(c => mode === 'classify'
  ? scanner.classifyOpportunity(c) : scanner.computeScaledScore(c));
process.stdout.write(JSON.stringify(results));
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script,
        (ROOT / "web/src/services/scanner-service.js").as_uri(), mode],
        input=json.dumps(payload, allow_nan=False), capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def market_cases(count=2000):
    rng = random.Random(SEED)
    cases = []
    for index in range(count):
        px = 10 ** rng.uniform(-2, 5)
        case = dict(coin="BTC", now=NOW, currentPx=px, markPx=px,
            change24h=rng.uniform(-35, 35), dayNtlVlm=10 ** rng.uniform(5, 10),
            oi=10 ** rng.uniform(5, 10), funding=rng.uniform(-0.12, 0.12),
            ath=px * rng.uniform(1, 6), atl=px * rng.uniform(0.01, 0.99))
        if rng.random() < 0.8:
            case["activeIndicators"] = {key: px * rng.uniform(0.6, 1.4) for key in
                ("vwap7d", "vwap30d", "vwap90d", "avwapWeek", "avwapMonth", "avwapQuarter")}
        if rng.random() < 0.8:
            case["cvdValue"] = rng.choice([0, None, rng.uniform(-1, 1)])
        for key in ("flowEntry", "whaleFlowEntry"):
            if rng.random() < 0.7:
                case[key] = dict(buyVol=rng.uniform(0, 10_000_000), sellVol=rng.uniform(0, 10_000_000))
        if rng.random() < 0.7:
            case["liquidations"] = [dict(time=NOW-rng.randint(-60_000, 1_800_000),
                value=rng.uniform(1, 2_000_000), side=rng.choice(["Buy", "Sell"]),
                px=px*rng.uniform(0.98, 1.02)) for _ in range(rng.randint(0, 5))]
        if rng.random() < 0.5:
            poc = px*rng.uniform(0.8, 1.2)
            case["monthlyVp"] = dict(pocPrice=poc, vahPrice=poc*1.05, valPrice=poc*0.95)
        if rng.random() < 0.5:
            case["weeklyCvd"] = dict(currCvd=rng.uniform(-1e7, 1e7), prevCvd=rng.uniform(-1e7, 1e7),
                priceChangeWowPct=rng.uniform(-20, 20), isBullDiv=rng.random()<0.2,
                isBearDiv=rng.random()<0.2, trend=rng.choice(["bullish", "bearish", "neutral"]))
        if rng.random() < 0.4:
            case["mispricingDeviation"] = rng.uniform(-5, 5)
        if rng.random() < 0.4:
            case["newsItems"] = [dict(title=f"Bitcoin ETF flows {index}", publishedAt=NOW-60_000,
                sentiment=rng.choice(["bullish", "bearish", "neutral"]), confidence=0.8)]
        if rng.random() < 0.3:
            case["activeJevSignal"] = dict(coin="BTC", action=rng.choice(["BUY", "SELL"]),
                conviction=rng.uniform(0, 1))
        cases.append(case)
    return cases


class ScoringSimulationTests(unittest.TestCase):
    def test_seeded_multistream_decisions_match_live_javascript(self):
        cases = market_cases()
        live = node_results(cases, "classify")
        self.assertEqual(len(live), len(cases))
        for index, (case, js) in enumerate(zip(cases, live)):
            py = classify(case)
            for key in SCORE_KEYS + DECISION_KEYS:
                self.assertEqual(py[key], js[key], f"seed={SEED} case={index} field={key}")
            for key in SCORE_KEYS:
                self.assertTrue(math.isfinite(js[key]) and 0 <= js[key] <= 100,
                                f"seed={SEED} case={index} field={key}")

    def test_seeded_weight_boundaries_match_live_javascript(self):
        rng = random.Random(SEED)
        score_names = ["ext", "liq", "vol", "fund", "vwap", "cvd", "whale", "news", "mispricing", "vp", "pool"]
        flags = {"isTestingResist": "is_testing_resist", "highCarryFriction": "high_carry_friction",
            "isAbsorption": "is_absorption", "isVpBreakout": "is_vp_breakout", "isPoolMagnet": "is_pool_magnet",
            "isCvdExtreme": "is_cvd_extreme"}
        cases = []
        for _ in range(3000):
            case = {name+"Score": rng.choice([0, 44.999, 45, 45.001, 100, -100, 200,
                rng.uniform(0, 100)]) for name in score_names}
            case.update({name: rng.choice([True, False]) for name in flags})
            cases.append(case)
        live = node_results(cases, "score")
        for index, (case, js) in enumerate(zip(cases, live)):
            py = model.compute_scaled_score(**{
                flags.get(k, k[:-5]+"_score" if k.endswith("Score") else k): v for k, v in case.items()})
            self.assertEqual(py, js, f"seed={SEED} score case={index}")
            self.assertTrue(isinstance(js, int) and 0 <= js <= 100)

    def test_price_unit_change_preserves_decision_when_notionals_are_fixed(self):
        for index, case in enumerate(market_cases(250)):
            original = classify(case)
            scaled = copy.deepcopy(case)
            for key in ("currentPx", "markPx", "ath", "atl"):
                scaled[key] *= 1000
            for key in scaled.get("activeIndicators", {}):
                scaled["activeIndicators"][key] *= 1000
            for key in scaled.get("monthlyVp", {}):
                scaled["monthlyVp"][key] *= 1000
            for event in scaled.get("liquidations", []):
                event["px"] *= 1000
            result = classify(scaled)
            for key in SCORE_KEYS + ("archetype", "setupDirection"):
                self.assertEqual(original[key], result[key], f"seed={SEED} unit case={index} field={key}")
            if result["setupEvidence"].get("price") is not None:
                result["setupEvidence"]["price"] /= 1000
            for key, value in original["setupEvidence"].items():
                if key == "price" and value is not None:
                    self.assertAlmostEqual(value, result["setupEvidence"][key], places=8)
                else:
                    self.assertEqual(value, result["setupEvidence"][key])

    def test_simulation_does_not_mutate_inputs_and_is_repeatable(self):
        for case in market_cases(100):
            untouched = copy.deepcopy(case)
            result = classify(case)
            self.assertEqual(case, untouched)
            self.assertEqual(result, classify(case))

    def test_nvda_vp_val_break_preserves_short_classification(self):
        case = {
            "coin": "NVDA",
            "change24h": -1.96,
            "currentPx": 203.06,
            "markPx": 203.06,
            "dayNtlVlm": 64_000_000,
            "oi": 88_000_000,
            "funding": 0.002,
            "activeIndicators": {
                "monthlyVp": {"pocPrice": 221.88, "vahPrice": 243.41, "valPrice": 214.19},
                "vwap30d": 221.08,
            },
            "now": NOW,
        }
        res_py = classify(case)
        res_js = node_results([case], "classify")[0]
        self.assertEqual(res_py["archetype"], model.Archetypes.VP_VAL_BREAK)
        self.assertEqual(res_py["setupDirection"], "short")
        self.assertEqual(res_js["archetype"], "VP VAL BREAK")
        self.assertEqual(res_js["setupDirection"], "short")
        self.assertEqual(res_py["triggerTag"], res_js["triggerTag"])


if __name__ == "__main__":
    unittest.main()
