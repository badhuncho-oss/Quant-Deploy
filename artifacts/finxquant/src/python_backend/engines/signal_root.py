"""
Engine 4: Signal Root Cause Mapper.

Maps the primary signal to a strategy archetype and scores regime fit.
Regime detection uses volatility quartile + directional drift.
"""
from __future__ import annotations

from dataclasses import dataclass

# Strategy archetypes
ARCHETYPES = [
    "MEAN_REVERSION",
    "TREND_FOLLOWING",
    "BREAKOUT",
    "ARBITRAGE",
    "MACRO_DRIVEN",
    "SENTIMENT_DRIVEN",
]

# Regime tags
REGIMES = [
    "HIGH_VOL_TRENDING",
    "HIGH_VOL_RANGING",
    "LOW_VOL_TRENDING",
    "LOW_VOL_RANGING",
]

# Regime fit matrix: archetype → best regime → multiplier
_FIT: dict = {
    "MEAN_REVERSION":   {"LOW_VOL_RANGING":  1.2, "HIGH_VOL_RANGING": 0.9, "LOW_VOL_TRENDING": 0.7, "HIGH_VOL_TRENDING": 0.6},
    "TREND_FOLLOWING":  {"LOW_VOL_TRENDING":  1.2, "HIGH_VOL_TRENDING": 0.8, "LOW_VOL_RANGING": 0.7, "HIGH_VOL_RANGING": 0.6},
    "BREAKOUT":         {"HIGH_VOL_TRENDING": 1.2, "LOW_VOL_TRENDING": 1.0, "HIGH_VOL_RANGING": 0.8, "LOW_VOL_RANGING": 0.6},
    "ARBITRAGE":        {"LOW_VOL_RANGING":   1.1, "LOW_VOL_TRENDING": 1.0, "HIGH_VOL_RANGING": 0.9, "HIGH_VOL_TRENDING": 0.8},
    "MACRO_DRIVEN":     {"HIGH_VOL_TRENDING": 1.1, "HIGH_VOL_RANGING": 1.0, "LOW_VOL_TRENDING": 0.9, "LOW_VOL_RANGING": 0.8},
    "SENTIMENT_DRIVEN": {"HIGH_VOL_RANGING":  1.1, "HIGH_VOL_TRENDING": 1.0, "LOW_VOL_RANGING": 0.9, "LOW_VOL_TRENDING": 0.8},
}


@dataclass
class SignalRootResult:
    root_category:    str     # which archetype best fits
    regime:           str     # current regime
    regime_fit_score: float   # 0–1
    category_mult:    float   # 0.6 – 1.2 applied to signal
    adjusted_signal:  float   # original signal × category_mult
    historical_edge:  float   # win_rate - 0.5, scaled


def run_signal_root(
    signal:      float,
    win_rate:    float,
    volatility:  float,       # annualised vol (e.g. 0.65)
    pct_change:  float,       # recent price move %
    rsi:         float = 50,
    atr_pct:     float = 0.01,
) -> SignalRootResult:
    s    = float(signal)
    wr   = max(0.0, min(1.0, float(win_rate)))
    atr  = max(0.0, float(atr_pct))
    pct  = float(pct_change)

    # ── Regime detection ─────────────────────────────────────────────────────
    high_vol  = atr > 0.012 or float(volatility) > 0.50
    trending  = abs(pct) > 0.8

    if high_vol and trending:
        regime = "HIGH_VOL_TRENDING"
    elif high_vol:
        regime = "HIGH_VOL_RANGING"
    elif trending:
        regime = "LOW_VOL_TRENDING"
    else:
        regime = "LOW_VOL_RANGING"

    # ── Archetype classification ─────────────────────────────────────────────
    # Simple heuristics from the available signals
    rsi_extreme = abs(float(rsi) - 50) > 25

    if rsi_extreme and not trending:
        category = "MEAN_REVERSION"
    elif trending and not high_vol:
        category = "TREND_FOLLOWING"
    elif trending and high_vol:
        category = "BREAKOUT"
    elif float(volatility) > 0.70:
        category = "MACRO_DRIVEN"
    elif abs(s) > 0.6:
        category = "SENTIMENT_DRIVEN"
    else:
        category = "TREND_FOLLOWING"   # default

    # ── Regime fit ───────────────────────────────────────────────────────────
    mult = _FIT.get(category, {}).get(regime, 0.8)

    # Fit score: normalise multiplier range [0.6, 1.2] → [0, 1]
    fit_score = (mult - 0.6) / 0.6

    historical_edge = (wr - 0.5) * 2.0   # -1 at 0% WR, 0 at 50%, +1 at 100%

    return SignalRootResult(
        root_category    = category,
        regime           = regime,
        regime_fit_score = round(fit_score, 4),
        category_mult    = round(mult, 4),
        adjusted_signal  = round(max(-1.0, min(1.0, s * mult)), 4),
        historical_edge  = round(historical_edge, 4),
    )
