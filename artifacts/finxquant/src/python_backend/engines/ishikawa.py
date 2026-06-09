"""
Engine 3: Ishikawa (Fishbone) Root Cause Decomposer.

Decomposes the composite signal into 6 causal branches.
Each branch returns a sub-score in [-1, +1].
Composite = weighted mean of all branches.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict


@dataclass
class IshikawaResult:
    branches:         Dict[str, float]   # branch_name → sub-score (-1 to +1)
    composite:        float              # weighted mean composite
    dominant_cause:   str               # highest |sub-score| branch
    fishbone_ascii:   str               # terminal art for logs


# Branch weights
_WEIGHTS = {
    "Trend":      0.20,
    "Momentum":   0.20,
    "Volatility": 0.15,
    "Volume":     0.15,
    "Macro":      0.15,
    "Sentiment":  0.15,
}


def run_ishikawa(
    signal: float,                  # master signal -1 to +1
    strategy_params: dict = None,   # frontend-computed indicators
) -> IshikawaResult:
    """
    Derive branch scores from available indicator data.
    Falls back to signal-proportional defaults when data is absent.

    strategy_params keys accepted (all optional):
      rsi, roc, ma_cross, adx, atr_pct, volume_ratio, z_score, pct_change
    """
    p = strategy_params or {}
    s = float(signal)

    # ── Trend ────────────────────────────────────────────────────────────────
    ma_cross = float(p.get("ma_cross", 0.5))
    adx      = float(p.get("adx", abs(s) * 0.8))
    trend    = _clamp(ma_cross * 2 - 1) * 0.6 + _clamp(adx) * 0.4 * (1 if s >= 0 else -1)

    # ── Momentum ─────────────────────────────────────────────────────────────
    rsi = float(p.get("rsi", 50 + s * 25))
    roc = float(p.get("roc", s))
    # RSI: > 50 → positive momentum for buys, < 50 → positive for sells
    rsi_score = _clamp((rsi - 50) / 50)
    mom = rsi_score * 0.6 + _clamp(roc) * 0.4

    # ── Volatility ───────────────────────────────────────────────────────────
    atr_pct = float(p.get("atr_pct", 0.01))
    # Low volatility → better signal quality → positive component
    vol_norm = _clamp(1.0 - atr_pct / 0.03)   # 1 at 0%, 0 at 3%+
    vola = vol_norm * (1 if s >= 0 else -1) * 0.5   # direction-agnostic dampener

    # ── Volume ───────────────────────────────────────────────────────────────
    vol_ratio = float(p.get("volume_ratio", 1.0))
    vol_surge = _clamp((vol_ratio - 1.0) / 2.0)   # 0 at 1×, 1 at 3×
    volume = vol_surge * (1 if s >= 0 else -1)

    # ── Macro ────────────────────────────────────────────────────────────────
    # No live macro feed — proxy with pct_change magnitude
    pct = float(p.get("pct_change", s * 5))
    macro = _clamp(pct / 3.0) * 0.7   # dampened — limited info

    # ── Sentiment ────────────────────────────────────────────────────────────
    # Proxy: consensus of momentum + volume
    sentiment = _clamp((mom + volume) / 2) * 0.85

    branches = {
        "Trend":      round(trend,     4),
        "Momentum":   round(mom,       4),
        "Volatility": round(vola,      4),
        "Volume":     round(volume,    4),
        "Macro":      round(macro,     4),
        "Sentiment":  round(sentiment, 4),
    }

    composite = sum(branches[k] * _WEIGHTS[k] for k in branches)
    composite = round(_clamp(composite), 4)

    dominant = max(branches, key=lambda k: abs(branches[k]))

    ascii_art = _make_fishbone(branches, composite)

    return IshikawaResult(
        branches       = branches,
        composite      = composite,
        dominant_cause = dominant,
        fishbone_ascii = ascii_art,
    )


def _clamp(x: float) -> float:
    return max(-1.0, min(1.0, float(x)))


def _make_fishbone(branches: dict, composite: float) -> str:
    direction = "BUY" if composite > 0.05 else "SELL" if composite < -0.05 else "HOLD"
    lines = [""]
    pad = max(len(k) for k in branches)
    for name, score in branches.items():
        bar = "█" * int(abs(score) * 10) + ("▶" if score >= 0 else "◀")
        lines.append(f"  {name.rjust(pad)} ({score:+.2f}) ─┤ {bar}")
    lines.append(f"  {'':>{pad}}        └─▶ [ SIGNAL CORE: {composite:+.2f} ] ─▶ {direction}")
    return "\n".join(lines)
