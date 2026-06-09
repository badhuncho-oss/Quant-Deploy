"""
Reporter — aggregates all 7 engine outputs into a final trade decision.

Composite score weights (must sum to 1.0):
  Kelly score         25%
  Self-learning conf  15%
  Ishikawa composite  15%
  Regime fit score    10%
  DOT total           15%
  Robustness score    10%
  MC p(profit)        10%

Dollar floor / ceiling enforced on final_dollars before unit derivation.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

from engines.kelly        import KellyResult
from engines.self_learning import SelfLearnResult
from engines.ishikawa     import IshikawaResult
from engines.signal_root  import SignalRootResult
from engines.dot_matrix   import DotResult
from engines.robustness   import RobustnessResult
from engines.monte_carlo  import MonteCarloResult


@dataclass
class FinalDecision:
    # ── Input summary ──────────────────────────────────────────────────────
    asset:          str
    current_price:  float
    capital:        float

    # ── Final output ───────────────────────────────────────────────────────
    direction:      str     # BUY | SELL | HOLD
    final_dollars:  float   # absolute dollar allocation
    final_units:    float   # derived from final_dollars / price
    pct_of_capital: float

    # ── Engine scores (for display) ────────────────────────────────────────
    composite_score:  float
    confidence_label: str

    kelly_fraction:        float
    kelly_risk_label:      str
    self_learn_confidence: float
    self_learn_trades:     int
    ishikawa_composite:    float
    ishikawa_dominant:     str
    regime:                str
    regime_fit_score:      float
    root_category:         str
    dot_total:             float
    dot_grade:             str
    robustness_score:      float
    robustness_label:      str
    mc_signal:             str
    mc_p_profit:           float
    mc_p_ruin:             float

    # ── MC percentile table ────────────────────────────────────────────────
    mc_p10:    float
    mc_p25:    float
    mc_median: float
    mc_p75:    float
    mc_p90:    float

    # ── Execution blocked? ─────────────────────────────────────────────────
    trade_blocked: bool
    block_reason:  str

    # ── Ishikawa branches for frontend fishbone chart ──────────────────────
    ishikawa_branches: dict

    def to_dict(self) -> dict:
        return asdict(self)


def build_decision(
    asset:         str,
    capital:       float,
    current_price: float,
    signal:        float,
    kelly:         KellyResult,
    selflearn:     SelfLearnResult,
    ishikawa:      IshikawaResult,
    root:          SignalRootResult,
    dot:           DotResult,
    robust:        RobustnessResult,
    mc:            MonteCarloResult,
) -> FinalDecision:

    # ── Direction ──────────────────────────────────────────────────────────
    adj_sig = root.adjusted_signal
    if adj_sig > 0.05:
        direction = "BUY"
    elif adj_sig < -0.05:
        direction = "SELL"
    else:
        direction = "HOLD"

    # ── Block check ────────────────────────────────────────────────────────
    blocked     = False
    block_reason = ""

    if capital < 10.0:
        blocked, block_reason = True, "Capital below $10 minimum"
    elif direction == "HOLD":
        blocked, block_reason = True, "Signal indeterminate (HOLD)"
    elif mc.mc_multiplier == 0.0:
        blocked, block_reason = True, "⛔ Trade BLOCKED by Monte Carlo (p_profit < 50%)"
    elif dot.block_trade:
        blocked, block_reason = True, "⛔ Trade BLOCKED by DOT Grade F (conviction too low)"
    elif robust.robustness_label == "DO NOT TRADE":
        blocked, block_reason = True, "⛔ Trade BLOCKED by Robustness Matrix (0/4 regimes positive)"

    # ── Dollar sizing (strict floor/ceiling) ──────────────────────────────
    if blocked:
        final_alloc = 0.0
    else:
        final_alloc = mc.final_dollars
        final_alloc = max(10.0, final_alloc)
        final_alloc = min(final_alloc, capital)

    final_units  = (final_alloc / current_price) if final_alloc >= 10.0 and current_price > 0 else 0.0
    pct_of_cap   = (final_alloc / capital * 100) if capital > 0 else 0.0

    # ── Composite score ────────────────────────────────────────────────────
    ish_norm  = (ishikawa.composite + 1) / 2     # -1..+1 → 0..1
    composite = (
        kelly.kelly_score             * 0.25 +
        selflearn.confidence_multiplier * 0.15 +
        ish_norm                      * 0.15 +
        root.regime_fit_score         * 0.10 +
        dot.dot_total                 * 0.15 +
        robust.robustness_score       * 0.10 +
        mc.probability_of_profit      * 0.10
    )
    composite = round(min(1.0, max(0.0, composite)), 4)

    if composite >= 0.75:
        conf_label = "HIGH CONVICTION"
    elif composite >= 0.55:
        conf_label = "MODERATE"
    elif composite >= 0.35:
        conf_label = "LOW"
    else:
        conf_label = "VERY LOW — CAUTION"

    return FinalDecision(
        asset          = asset,
        current_price  = current_price,
        capital        = capital,
        direction      = direction,
        final_dollars  = round(final_alloc, 2),
        final_units    = round(final_units, 6),
        pct_of_capital = round(pct_of_cap, 2),

        composite_score  = composite,
        confidence_label = conf_label,

        kelly_fraction        = kelly.kelly_fraction,
        kelly_risk_label      = kelly.risk_label,
        self_learn_confidence = selflearn.confidence_multiplier,
        self_learn_trades     = selflearn.trades_observed,
        ishikawa_composite    = ishikawa.composite,
        ishikawa_dominant     = ishikawa.dominant_cause,
        regime                = root.regime,
        regime_fit_score      = root.regime_fit_score,
        root_category         = root.root_category,
        dot_total             = dot.dot_total,
        dot_grade             = dot.grade,
        robustness_score      = robust.robustness_score,
        robustness_label      = robust.robustness_label,
        mc_signal             = mc.mc_signal,
        mc_p_profit           = mc.probability_of_profit,
        mc_p_ruin             = mc.probability_of_ruin,

        mc_p10    = mc.p10_final,
        mc_p25    = mc.p25_final,
        mc_median = mc.median_final,
        mc_p75    = mc.p75_final,
        mc_p90    = mc.p90_final,

        trade_blocked = blocked,
        block_reason  = block_reason,

        ishikawa_branches = ishikawa.branches,
    )
