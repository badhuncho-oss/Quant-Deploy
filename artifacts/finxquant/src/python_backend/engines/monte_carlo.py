"""
Engine 7: Monte Carlo Significance Tester.

Simulates N equity curves starting from user capital.
Tracks cash balances (dollar-based) not unit counts.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class MonteCarloResult:
    n_simulations:        int
    p10_final:            float   # 10th percentile final equity ($)
    p25_final:            float
    median_final:         float
    p75_final:            float
    p90_final:            float
    max_drawdown_median:  float   # median max drawdown ($)
    probability_of_profit: float  # % sims ending above starting capital
    probability_of_ruin:  float   # % sims losing > 50% of capital
    mc_signal:            str     # CONFIRMED | MARGINAL | REJECTED
    mc_multiplier:        float   # 1.0 | 0.6 | 0.0
    final_dollars:        float   # robustness_dollars × mc_multiplier


def run_monte_carlo(
    capital:          float,
    win_rate:         float,
    avg_win:          float,   # return fraction (e.g. 0.034)
    avg_loss:         float,   # return fraction (e.g. 0.021) positive
    robustness_dollars: float,
    n_simulations:    int = 1000,
    trading_days:     int = 252,
    seed:             int = 42,
) -> MonteCarloResult:
    rng = np.random.default_rng(seed)
    cap = max(10.0, float(capital))
    wr  = max(0.0,  min(1.0, float(win_rate)))
    aw  = max(1e-6, float(avg_win))
    al  = max(1e-6, float(avg_loss))

    # Simulate equity curves
    draws     = rng.random((n_simulations, trading_days))
    win_mask  = draws < wr

    # Dollar returns per day: bet fixed fraction each day
    frac      = 0.1   # each sim bets 10% of starting capital per day
    daily_win = cap * frac * aw
    daily_los = cap * frac * al

    daily_pnl = np.where(win_mask, daily_win, -daily_los)
    cum_pnl   = np.cumsum(daily_pnl, axis=1)
    final_eq  = cap + cum_pnl[:, -1]

    # Max drawdown per sim (dollar drawdown from running peak)
    running_peak = np.maximum.accumulate(cap + cum_pnl, axis=1)
    drawdowns    = running_peak - (cap + cum_pnl)
    max_dd_each  = np.max(drawdowns, axis=1)
    dd_median    = float(np.median(max_dd_each))

    p10, p25, med, p75, p90 = np.percentile(final_eq, [10, 25, 50, 75, 90])

    p_profit = float(np.mean(final_eq > cap))
    p_ruin   = float(np.mean(final_eq < cap * 0.5))

    if p_profit >= 0.65:
        signal, mult = "CONFIRMED", 1.0
    elif p_profit >= 0.50:
        signal, mult = "MARGINAL", 0.6
    else:
        signal, mult = "REJECTED", 0.0

    final_alloc = robustness_dollars * mult
    if mult > 0:
        final_alloc = max(10.0, min(final_alloc, cap))
    else:
        final_alloc = 0.0

    return MonteCarloResult(
        n_simulations         = n_simulations,
        p10_final             = round(float(p10),   2),
        p25_final             = round(float(p25),   2),
        median_final          = round(float(med),   2),
        p75_final             = round(float(p75),   2),
        p90_final             = round(float(p90),   2),
        max_drawdown_median   = round(dd_median,    2),
        probability_of_profit = round(p_profit,     4),
        probability_of_ruin   = round(p_ruin,       4),
        mc_signal             = signal,
        mc_multiplier         = mult,
        final_dollars         = round(final_alloc,  2),
    )
