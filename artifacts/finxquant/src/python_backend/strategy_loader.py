"""
Strategy Loader — StrategyConfig dataclass.

Accepts strategy parameters from API request body.
Validates and normalises all fields before engine execution.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict


@dataclass
class StrategyConfig:
    strategy_name:   str
    asset:           str
    capital:         float   # available cash ($), min $10
    signal:          float   # -1.0 (strong sell) → +1.0 (strong buy)
    win_rate:        float   # historical 0–1
    avg_win:         float   # average winning return fraction (e.g. 0.034)
    avg_loss:        float   # average losing return fraction (positive, e.g. 0.021)
    volatility:      float   # annualised vol (e.g. 0.65)
    current_price:   float   # latest price
    kelly_mode:      str     # FULL | HALF | QUARTER
    strategy_params: Dict    = field(default_factory=dict)

    def validate(self) -> None:
        if self.capital < 10.0:
            raise ValueError(f"Capital ${self.capital:.2f} is below minimum $10.00")
        if not (-1.0 <= self.signal <= 1.0):
            raise ValueError(f"Signal {self.signal} out of range [-1, 1]")
        if not (0.0 <= self.win_rate <= 1.0):
            raise ValueError(f"win_rate {self.win_rate} out of range [0, 1]")
        if self.avg_win <= 0:
            raise ValueError("avg_win must be > 0")
        if self.avg_loss <= 0:
            raise ValueError("avg_loss must be > 0")
        if self.current_price <= 0:
            raise ValueError("current_price must be > 0")


def strategy_from_dict(d: dict) -> StrategyConfig:
    """Build and validate a StrategyConfig from an API request dict."""
    cfg = StrategyConfig(
        strategy_name   = str(d.get("strategy_name", "default")),
        asset           = str(d.get("asset", d.get("symbol", "UNKNOWN"))),
        capital         = max(10.0, float(d.get("capital", 100.0))),
        signal          = max(-1.0, min(1.0, float(d.get("signal", 0.0)))),
        win_rate        = max(0.0, min(1.0, float(d.get("win_rate", 0.5)))),
        avg_win         = max(1e-6, float(d.get("avg_win", 0.02))),
        avg_loss        = max(1e-6, float(d.get("avg_loss", 0.015))),
        volatility      = max(0.0, float(d.get("volatility", 0.3))),
        current_price   = max(1e-6, float(d.get("current_price", 1.0))),
        kelly_mode      = str(d.get("kelly_mode", "HALF")).upper(),
        strategy_params = dict(d.get("strategy_params", {})),
    )
    cfg.validate()
    return cfg
