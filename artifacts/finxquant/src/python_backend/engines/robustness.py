"""
Engine 6: Robustness Matrix — stress-test across 4 market regimes.

Evaluates whether the strategy edge survives regime shifts.
Position size adjustment is applied directly to dollar allocation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


SCENARIOS = [
    {"name": "Normal Market",    "vol_mult": 1.0,  "drift_mult":  1.0},
    {"name": "High Volatility",  "vol_mult": 2.5,  "drift_mult":  0.7},
    {"name": "Crash / Drawdown", "vol_mult": 4.0,  "drift_mult": -1.5},
    {"name": "Low Vol Bull",     "vol_mult": 0.5,  "drift_mult":  1.8},
]


@dataclass
class ScenarioResult:
    name:             str
    sim_win_rate:     float
    sim_kelly:        float
    pnl_estimate:     float   # $ estimate
    positive:         bool    # kelly > 0


@dataclass
class RobustnessResult:
    scenarios:        List[ScenarioResult]
    robustness_score: float   # 0–1 (fraction of positive scenarios)
    robustness_label: str     # ROBUST | MOSTLY ROBUST | FRAGILE | DO NOT TRADE
    final_dollars:    float   # adjusted_kelly_dollars × robustness_score


def _kelly_formula(win_rate: float, avg_win: float, avg_loss: float) -> float:
    if avg_loss < 1e-9:
        return 0.0
    f = (win_rate / avg_loss) - ((1.0 - win_rate) / avg_win)
    return max(0.0, min(1.0, f))


def run_robustness(
    capital:              float,
    win_rate:             float,
    avg_win:              float,
    avg_loss:             float,
    adjusted_kelly_dollars: float,
) -> RobustnessResult:
    wr  = max(0.0, min(1.0, float(win_rate)))
    aw  = max(1e-6, float(avg_win))
    al  = max(1e-6, float(avg_loss))
    cap = max(10.0, float(capital))

    results: List[ScenarioResult] = []

    for sc in SCENARIOS:
        vm  = sc["vol_mult"]
        dm  = sc["drift_mult"]

        sim_wr    = max(0.0, min(1.0, wr * dm * (1.0 / (vm ** 0.3))))
        sim_kelly = _kelly_formula(sim_wr, aw, al * vm)
        pnl_est   = cap * sim_kelly * sim_wr

        results.append(ScenarioResult(
            name         = sc["name"],
            sim_win_rate = round(sim_wr,    4),
            sim_kelly    = round(sim_kelly, 4),
            pnl_estimate = round(pnl_est,   2),
            positive     = sim_kelly > 0,
        ))

    n_pos = sum(1 for r in results if r.positive)
    score = n_pos / len(results)

    if n_pos == 4:
        label = "ROBUST"
    elif n_pos == 3:
        label = "MOSTLY ROBUST"
    elif n_pos == 2:
        label = "FRAGILE"
    else:
        label = "DO NOT TRADE"

    # Dollar adjustment: multiply by robustness fraction
    final_dollars = adjusted_kelly_dollars * score
    final_dollars = max(10.0, final_dollars) if score > 0 else 0.0
    final_dollars = min(final_dollars, cap)

    return RobustnessResult(
        scenarios        = results,
        robustness_score = round(score, 4),
        robustness_label = label,
        final_dollars    = round(final_dollars, 2),
    )
