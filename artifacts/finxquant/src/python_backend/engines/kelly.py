"""
Engine 1: Kelly Criterion — dollar-based position sizer.

Uses the discrete Kelly formula:
  f* = (win_rate / avg_loss) - ((1 - win_rate) / avg_win)

All outputs are denominated in USD. Units are a secondary derivation.
"""
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class KellyResult:
    kelly_fraction:     float   # raw full Kelly (0–1)
    half_kelly:         float   # half-Kelly (default mode)
    recommended_dollars: float  # $-sized position (floor/ceil applied)
    recommended_units:  float   # derived units = dollars / price
    risk_label:         str     # AGGRESSIVE | MODERATE | CONSERVATIVE
    kelly_score:        float   # normalised 0–1 for composite


def run_kelly(
    capital:       float,
    win_rate:      float,
    avg_win:       float,
    avg_loss:      float,
    current_price: float,
    kelly_mode:    str = "HALF",   # FULL | HALF | QUARTER
) -> KellyResult:
    """
    Parameters
    ----------
    capital       : total available cash ($)
    win_rate      : historical win rate 0–1
    avg_win       : average winning trade return (e.g. 0.034 = 3.4%)
    avg_loss      : average losing trade return — positive number (e.g. 0.021)
    current_price : asset price for unit conversion
    kelly_mode    : sizing conservatism
    """
    capital       = max(10.0, float(capital))
    win_rate      = max(0.0,  min(1.0, float(win_rate)))
    avg_win       = max(1e-6, float(avg_win))
    avg_loss      = max(1e-6, float(avg_loss))
    current_price = max(1e-6, float(current_price))

    # Discrete Kelly formula
    if avg_loss < 1e-9:
        raw_fraction = 0.0
    else:
        raw_fraction = (win_rate / avg_loss) - ((1.0 - win_rate) / avg_win)

    raw_fraction = max(0.0, min(1.0, raw_fraction))

    # Apply mode
    if kelly_mode == "FULL":
        fraction = raw_fraction
    elif kelly_mode == "QUARTER":
        fraction = raw_fraction * 0.25
    else:                          # HALF (default)
        fraction = raw_fraction * 0.5

    # Dollar sizing — hard floor $10, hard ceiling = total capital
    dollars = capital * fraction
    dollars = max(10.0, dollars)
    dollars = min(dollars, capital)

    units = dollars / current_price

    # Risk label
    if fraction > 0.40:
        label = "AGGRESSIVE"
    elif fraction > 0.15:
        label = "MODERATE"
    else:
        label = "CONSERVATIVE"

    # Normalised score for composite (0 at f=0, 1 at f=0.5+)
    kelly_score = min(1.0, raw_fraction * 2.0)

    return KellyResult(
        kelly_fraction      = round(raw_fraction, 4),
        half_kelly          = round(raw_fraction * 0.5, 4),
        recommended_dollars = round(dollars, 2),
        recommended_units   = round(units, 6),
        risk_label          = label,
        kelly_score         = round(kelly_score, 4),
    )
