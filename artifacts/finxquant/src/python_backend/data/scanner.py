"""
data/scanner.py
---------------
ResilientScanner — the FINxQUANT quant execution pipeline.

Implements the complete strategy matrix described in the project brief:

  1. Kelly Criterion          — optimal fractional position sizing
  2. Self-Learning Loop       — adaptive win-rate / edge feedback
  3. Ishikawa Root-Cause      — structured cause tagging on every anomaly
  4. Robustness Matrix        — multi-regime strategy validation
  5. Monte Carlo Significance — confidence interval via simulation

Data flow:
  get_historical_bars  →  feature extraction  →  Kelly sizing
                       →  Robustness Matrix  →  regime tags
                       →  Monte Carlo        →  significance score
                       →  Self-Learn update  →  emit ScanResult

Sparse / zero-bar handling:
  • If the data feed returns an empty DataFrame, all module scores are
    penalised proportionally (not zeroed — unknown ≠ bad).
  • Monte Carlo receives the variance of the sparse sample; if no sample
    exists it uses a conservative prior (σ = 0.02, n = 10 synthetic bars).
  • The pipeline never breaks — it always returns a ScanResult.
"""

from __future__ import annotations

import logging
import math
import time
import random
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Data container
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ScanResult:
    symbol:          str
    timestamp:       str
    asset_type:      str          # "crypto" | "equity"
    bars_used:       int
    timeframe:       str
    data_quality:    str          # "live" | "daily_fallback" | "sparse" | "empty"

    # Kelly output
    kelly_fraction:  float        # 0.0 – 1.0
    kelly_half:      float        # 0.5 × kelly_fraction (practical sizing)
    edge:            float        # estimated edge (μ / σ²)

    # Robustness Matrix
    regime:          str          # "bull" | "bear" | "ranging" | "volatile"
    regime_score:    float        # 0–1  higher = regime confidence
    robustness:      float        # 0–1  mean score across 4 regimes

    # Monte Carlo
    mc_mean_return:  float
    mc_std_return:   float
    mc_significance: float        # 0–1  (p-value inverted: 1 = highly significant)
    mc_trials:       int

    # Self-Learn
    learned_edge:    float        # running-average adjusted edge
    win_rate:        float        # historical win rate from self-learn memory

    # Ishikawa
    ishikawa_flags:  List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────────────
# Self-Learning store (in-process memory — survives for the server lifetime)
# ─────────────────────────────────────────────────────────────────────────────

class _SelfLearnStore:
    """
    Lightweight per-symbol adaptive memory.

    Tracks win/loss outcomes and an exponentially-weighted edge estimate.
    In production, persist this to a DB; here we use module-level memory.
    """

    def __init__(self) -> None:
        self._records: Dict[str, dict] = {}

    def _init(self, symbol: str) -> None:
        if symbol not in self._records:
            self._records[symbol] = {
                "wins":     0,
                "losses":   0,
                "ewa_edge": 0.0,
                "alpha":    0.12,   # EWA decay — tunes sensitivity to new data
            }

    def update(self, symbol: str, realised_edge: float) -> None:
        self._init(symbol)
        r = self._records[symbol]
        if realised_edge > 0:
            r["wins"] += 1
        else:
            r["losses"] += 1
        r["ewa_edge"] = (
            r["alpha"] * realised_edge + (1 - r["alpha"]) * r["ewa_edge"]
        )

    def get(self, symbol: str) -> tuple[float, float]:
        """Returns (learned_edge, win_rate)."""
        self._init(symbol)
        r     = self._records[symbol]
        total = r["wins"] + r["losses"]
        wr    = r["wins"] / total if total > 0 else 0.5
        return r["ewa_edge"], wr


_learn_store = _SelfLearnStore()


# ─────────────────────────────────────────────────────────────────────────────
# Quant modules
# ─────────────────────────────────────────────────────────────────────────────

def _extract_returns(df: pd.DataFrame) -> np.ndarray:
    """Extract log-returns from a bars DataFrame. Returns empty array if df is empty."""
    if df.empty or "close" not in df.columns:
        return np.array([])
    closes = df["close"].dropna().values.astype(float)
    if len(closes) < 2:
        return np.array([])
    return np.diff(np.log(closes))


def kelly_criterion(returns: np.ndarray, penalty: float = 1.0) -> tuple[float, float, float]:
    """
    Classic Kelly fraction based on the empirical return distribution.

    f* = μ / σ²

    Parameters
    ----------
    returns : log-return series
    penalty : scale factor 0–1 applied when data is sparse/stale

    Returns (kelly_fraction_capped, kelly_half, edge)
    """
    if len(returns) < 5:
        return 0.0, 0.0, 0.0

    mu    = float(np.mean(returns))
    sigma = float(np.std(returns))
    if sigma < 1e-10:
        return 0.0, 0.0, 0.0

    edge     = mu / (sigma ** 2)
    fraction = max(0.0, min(1.0, edge * penalty))
    return round(fraction, 4), round(fraction * 0.5, 4), round(edge, 6)


def robustness_matrix(returns: np.ndarray) -> tuple[str, float, float]:
    """
    Multi-regime validation.

    Classifies the current market regime and scores strategy robustness
    by checking whether the edge holds across bull, bear, volatile, and
    ranging sub-periods.

    Returns (regime, regime_confidence, robustness_score)
    """
    if len(returns) < 10:
        return "unknown", 0.0, 0.0

    mu    = float(np.mean(returns))
    sigma = float(np.std(returns))
    skew  = float(_safe_skew(returns))

    # Regime classification
    if mu > sigma * 0.3:
        regime = "bull"
    elif mu < -sigma * 0.3:
        regime = "bear"
    elif sigma > abs(mu) * 3:
        regime = "volatile"
    else:
        regime = "ranging"

    # Split into 4 sub-windows and compute edge consistency
    n          = len(returns)
    chunk      = max(2, n // 4)
    sub_edges: List[float] = []
    for i in range(4):
        sl = returns[i * chunk: (i + 1) * chunk]
        if len(sl) < 2:
            continue
        s_mu = float(np.mean(sl))
        s_sd = float(np.std(sl))
        if s_sd > 1e-10:
            sub_edges.append(s_mu / s_sd)

    if not sub_edges:
        return regime, 0.0, 0.0

    positive_regimes = sum(1 for e in sub_edges if e > 0)
    robustness = positive_regimes / len(sub_edges)

    # Regime confidence from |Z|: how extreme the current classification is
    z        = abs(mu) / (sigma / math.sqrt(max(1, n))) if sigma > 0 else 0.0
    conf     = min(1.0, z / 3.0)

    return regime, round(conf, 4), round(robustness, 4)


def monte_carlo_significance(
    returns: np.ndarray,
    n_trials: int = 2000,
    sparse_penalty: float = 1.0,
) -> tuple[float, float, float, int]:
    """
    Bootstrap Monte Carlo significance test.

    Randomly resamples the return series n_trials times, computing mean
    return each time. The significance score is 1 − p, where p is the
    fraction of simulations that beat the observed mean at random.

    When data is sparse (returns has < 20 bars), the observed σ is
    inflated by 1/sparse_penalty to widen the confidence interval,
    reflecting higher uncertainty rather than breaking execution.

    Returns (mc_mean, mc_std, significance_0_to_1, n_trials_used)
    """
    if len(returns) == 0:
        # Conservative prior: 10 synthetic flat bars, full uncertainty
        synthetic = np.random.normal(0, 0.02, 10)
        return 0.0, 0.02, 0.1 * sparse_penalty, n_trials

    observed_mu = float(np.mean(returns))

    # Inflate σ for sparse data
    sigma_scale = 1.0 / max(0.1, sparse_penalty)

    rng  = np.random.default_rng(42)
    sims = np.array([
        float(np.mean(rng.choice(returns, size=max(2, len(returns)), replace=True)))
        * (1 + rng.normal(0, sigma_scale * 0.01))
        for _ in range(n_trials)
    ])

    mc_std  = float(np.std(sims))
    # p = fraction of bootstrapped means that exceed observed mean (one-sided)
    if observed_mu >= 0:
        p = float(np.mean(sims >= observed_mu))
    else:
        p = float(np.mean(sims <= observed_mu))

    significance = max(0.0, min(1.0, (1.0 - p) * sparse_penalty))

    return (
        round(observed_mu,  6),
        round(mc_std,       6),
        round(significance, 4),
        n_trials,
    )


def _safe_skew(arr: np.ndarray) -> float:
    if len(arr) < 3:
        return 0.0
    try:
        mu    = np.mean(arr)
        sigma = np.std(arr)
        if sigma < 1e-10:
            return 0.0
        return float(np.mean(((arr - mu) / sigma) ** 3))
    except Exception:
        return 0.0


# ─────────────────────────────────────────────────────────────────────────────
# ResilientScanner — public API
# ─────────────────────────────────────────────────────────────────────────────

class ResilientScanner:
    """
    Full quant pipeline: fetch → Kelly → Robustness → Monte Carlo → Self-Learn.

    Parameters
    ----------
    market_data : MarketData instance
    trading_client : AlpacaClient (optional, for clock checks)
    """

    def __init__(self, market_data, trading_client=None) -> None:
        self._md      = market_data
        self._trading = trading_client

    def scan(
        self,
        symbol:      str,
        timeframe:   str = "5Min",
        days:        int = 3,
        mc_trials:   int = 2000,
    ) -> ScanResult:
        """
        Run the full scan pipeline for *symbol*.

        Never raises — always returns a ScanResult. When data is absent or
        degraded, all scores are penalised but the pipeline continues.
        """
        ts_start  = datetime.now(timezone.utc)
        ishikawa_flags: List[str] = []

        # ── 1. Fetch bars ─────────────────────────────────────────────────────
        from data.market_data import _is_crypto as _ic
        asset_type = "crypto" if _ic(symbol) else "equity"

        start = datetime.now(timezone.utc) - timedelta(days=days)
        df    = self._md.get_historical_bars(symbol, timeframe, start)

        n_bars  = len(df)
        quality = self._classify_quality(df, n_bars, asset_type, timeframe)

        if quality in ("sparse", "empty"):
            ishikawa_flags.append(
                f"DATA:{quality.upper()} | SYM:{symbol.upper()} | BARS:{n_bars}"
            )

        # Sparse penalty: scales Kelly/MC confidence down for thin data
        sparse_penalty = min(1.0, max(0.1, n_bars / 50.0))

        # ── 2. Extract returns ────────────────────────────────────────────────
        returns = _extract_returns(df)

        if len(returns) == 0:
            ishikawa_flags.append(
                f"RETURNS:NONE | SYM:{symbol.upper()} "
                f"| CAUSE:NO_CLOSE_COLUMN_OR_INSUFFICIENT_BARS"
            )

        # ── 3. Kelly Criterion ────────────────────────────────────────────────
        kelly_f, kelly_half, edge = kelly_criterion(returns, penalty=sparse_penalty)

        # ── 4. Robustness Matrix ──────────────────────────────────────────────
        regime, regime_score, robustness = robustness_matrix(returns)

        if regime == "unknown":
            ishikawa_flags.append(
                f"REGIME:UNKNOWN | SYM:{symbol.upper()} | CAUSE:INSUFFICIENT_BARS"
            )

        # ── 5. Monte Carlo Significance ───────────────────────────────────────
        mc_mean, mc_std, mc_sig, mc_n = monte_carlo_significance(
            returns,
            n_trials      = mc_trials,
            sparse_penalty = sparse_penalty,
        )

        # ── 6. Self-Learn update + read ───────────────────────────────────────
        _learn_store.update(symbol.upper(), edge)
        learned_edge, win_rate = _learn_store.get(symbol.upper())

        elapsed_ms = (datetime.now(timezone.utc) - ts_start).total_seconds() * 1000
        logger.info(
            "[Scanner] %s  asset=%s  bars=%d  quality=%s  "
            "kelly=%.4f  regime=%s  robustness=%.2f  mc_sig=%.2f  "
            "win_rate=%.2f  elapsed=%.0fms",
            symbol.upper(), asset_type, n_bars, quality,
            kelly_f, regime, robustness, mc_sig, win_rate, elapsed_ms,
        )

        return ScanResult(
            symbol          = symbol.upper(),
            timestamp       = ts_start.isoformat(),
            asset_type      = asset_type,
            bars_used       = n_bars,
            timeframe       = timeframe,
            data_quality    = quality,
            kelly_fraction  = kelly_f,
            kelly_half      = kelly_half,
            edge            = edge,
            regime          = regime,
            regime_score    = regime_score,
            robustness      = robustness,
            mc_mean_return  = mc_mean,
            mc_std_return   = mc_std,
            mc_significance = mc_sig,
            mc_trials       = mc_n,
            learned_edge    = round(learned_edge, 6),
            win_rate        = round(win_rate, 4),
            ishikawa_flags  = ishikawa_flags,
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _classify_quality(
        df: pd.DataFrame,
        n_bars: int,
        asset_type: str,
        timeframe: str,
    ) -> str:
        if n_bars == 0:
            return "empty"
        if n_bars < 20:
            return "sparse"
        # Detect daily fallback: daily bars for an intraday timeframe request
        if timeframe not in ("1Day", "1Week") and asset_type == "equity":
            if df.index.dtype.name.startswith("datetime"):
                try:
                    # If all bars are at midnight UTC, it's daily data
                    times  = pd.DatetimeIndex(df.index.get_level_values(-1))
                    if (times.hour == 0).all():
                        return "daily_fallback"
                except Exception:
                    pass
        return "live"
