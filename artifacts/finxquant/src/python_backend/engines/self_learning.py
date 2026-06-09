"""
Engine 2: Self-Learning Adaptive Weight.

Maintains a rolling JSON memory of the last N trades per strategy.
Computes a confidence multiplier via rolling Sharpe → sigmoid mapping.
Multiplier is applied directly to dollar allocation (not fraction).

Memory file: memory/strategy_performance.json
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Dict

MEMORY_PATH = Path(__file__).parent.parent / "memory" / "strategy_performance.json"
WINDOW = 20   # rolling trades


@dataclass
class SelfLearnResult:
    strategy_name:         str
    trades_observed:       int
    recent_win_rate:       float
    rolling_sharpe:        float
    confidence_multiplier: float   # 0.3 – 1.0
    adjusted_dollars:      float   # kelly_dollars * confidence_multiplier


# ── Persistence helpers ──────────────────────────────────────────────────────

def _load_memory() -> Dict:
    if MEMORY_PATH.exists():
        try:
            return json.loads(MEMORY_PATH.read_text())
        except Exception:
            pass
    return {}


def _save_memory(data: Dict) -> None:
    MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    MEMORY_PATH.write_text(json.dumps(data, indent=2))


# ── Sigmoid helper ──────────────────────────────────────────────────────────

def _sigmoid(x: float) -> float:
    """Maps any real to (0, 1). We remap Sharpe → [0.3, 1.0]."""
    s = 1.0 / (1.0 + math.exp(-x))
    return 0.3 + s * 0.7   # scale: 0 Sharpe → ~0.65, +1 → ~0.84, -1 → ~0.46


# ── Engine ───────────────────────────────────────────────────────────────────

def record_trade(
    strategy_name: str,
    signal: float,
    outcome: str,         # "win" | "loss"
    dollar_pnl: float,
    pnl_pct: float,
) -> None:
    """Append a completed trade to rolling memory."""
    data = _load_memory()
    trades: List[dict] = data.get(strategy_name, [])
    trades.append({
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "signal":    signal,
        "outcome":   outcome,
        "dollar_pnl": dollar_pnl,
        "pnl_pct":   pnl_pct,
    })
    # Keep rolling window
    data[strategy_name] = trades[-WINDOW:]
    _save_memory(data)


def run_self_learning(
    strategy_name:  str,
    kelly_dollars:  float,
) -> SelfLearnResult:
    data   = _load_memory()
    trades = data.get(strategy_name, [])
    n      = len(trades)

    if n == 0:
        # Neutral prior
        return SelfLearnResult(
            strategy_name         = strategy_name,
            trades_observed       = 0,
            recent_win_rate       = 0.5,
            rolling_sharpe        = 0.0,
            confidence_multiplier = 0.5,
            adjusted_dollars      = round(kelly_dollars * 0.5, 2),
        )

    wins            = sum(1 for t in trades if t.get("outcome") == "win")
    recent_win_rate = wins / n

    pnl_pcts = [t.get("pnl_pct", 0.0) for t in trades]
    mean_pct = sum(pnl_pcts) / len(pnl_pcts)
    std_pct  = (
        math.sqrt(sum((x - mean_pct) ** 2 for x in pnl_pcts) / len(pnl_pcts))
        if len(pnl_pcts) > 1 else 1e-6
    )
    rolling_sharpe = (mean_pct / std_pct) * math.sqrt(252) if std_pct > 1e-9 else 0.0

    conf        = _sigmoid(rolling_sharpe)
    adj_dollars = round(kelly_dollars * conf, 2)
    adj_dollars = max(10.0, adj_dollars)

    return SelfLearnResult(
        strategy_name         = strategy_name,
        trades_observed       = n,
        recent_win_rate       = round(recent_win_rate, 4),
        rolling_sharpe        = round(rolling_sharpe, 4),
        confidence_multiplier = round(conf, 4),
        adjusted_dollars      = adj_dollars,
    )
