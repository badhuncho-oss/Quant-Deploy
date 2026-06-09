"""
Engine 5: DOT Score Matrix — Direction × Odds × Timing.

Three-axis conviction score. Output grade gates trade execution.

Grade scale:
  A (≥0.75) — STRONG SIGNAL
  B (≥0.55) — MODERATE SIGNAL
  C (≥0.35) — WEAK SIGNAL
  F (<0.35)  — NO TRADE
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class DotResult:
    D:          float   # Direction score 0–1
    O:          float   # Odds score 0–1
    T:          float   # Timing score 0–1
    dot_total:  float   # Weighted composite 0–1
    grade:      str     # A | B | C | F
    grade_label: str    # human label
    block_trade: bool   # True when grade == F


def run_dot_matrix(
    adjusted_signal:      float,   # from signal_root
    ishikawa_composite:   float,   # from ishikawa
    win_rate:             float,
    avg_win:              float,
    avg_loss:             float,
    atr_pct:              float,
    strength:             float,   # 0–1 signal strength from scan
    max_historical_vol:   float = 0.03,   # reference ATR% for timing normalisation
) -> DotResult:
    wr  = max(0.0, min(1.0, float(win_rate)))
    aw  = max(1e-6, float(avg_win))
    al  = max(1e-6, float(avg_loss))
    atr = max(0.0, float(atr_pct))
    mv  = max(atr + 1e-9, float(max_historical_vol))

    # Direction: conviction strength × Ishikawa confidence
    D = min(1.0, abs(float(adjusted_signal)) * abs(float(ishikawa_composite)))
    # Blend with raw strength
    D = min(1.0, D * 0.7 + float(strength) * 0.3)

    # Odds: expected value proxy
    O = min(1.0, wr * (aw / (aw + al)))

    # Timing: lower volatility = better entry timing
    T = max(0.0, 1.0 - atr / mv)

    total = D * 0.40 + O * 0.35 + T * 0.25

    if total >= 0.75:
        grade, label = "A", "STRONG SIGNAL"
    elif total >= 0.55:
        grade, label = "B", "MODERATE SIGNAL"
    elif total >= 0.35:
        grade, label = "C", "WEAK SIGNAL"
    else:
        grade, label = "F", "NO TRADE"

    return DotResult(
        D           = round(D,     4),
        O           = round(O,     4),
        T           = round(T,     4),
        dot_total   = round(total, 4),
        grade       = grade,
        grade_label = label,
        block_trade = grade == "F",
    )
