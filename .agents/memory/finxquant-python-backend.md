---
name: FINxQUANT Python Backend
description: 7-engine quant system — layout, workflow, proxy wiring, and key design decisions.
---

## Layout
- Backend root: `artifacts/finxquant/src/python_backend/`
- Engines: `engines/kelly.py`, `self_learning.py`, `ishikawa.py`, `signal_root.py`, `dot_matrix.py`, `robustness.py`, `monte_carlo.py`
- Aggregator: `reporter.py` → `FinalDecision` dataclass
- Config model: `strategy_loader.py` → `StrategyConfig`
- Entry point: `main.py` — `/analyze` POST endpoint (runs all 7 engines)

## Workflow command
```
cd artifacts/finxquant/src/python_backend && PYTHONPATH=$(pwd) uvicorn main:app --host 0.0.0.0 --port 8001 --reload
```
Workflow name: `artifacts/finxquant/src/python_backend: Python Quant Backend`

## Proxy
Express route: `GET|POST /api/quant/*` → `http://localhost:8001/<path>` via `artifacts/api-server/src/routes/alpaca-quant.ts`

## Frontend integration
`AgentControlPanel.jsx` PHASE 3 calls `runQuantAnalyze()` from `alpacaApi.js` → `/api/quant/analyze`. Falls back to local JS sizing if Python backend is unavailable (503).

## Dollar-based design
All engines work in USD (not fractional units). `final_dollars` is derived from a chain: Kelly → Self-Learn → Robustness → Monte Carlo. Unit count = `final_dollars / current_price` is a secondary derivation.

## Block conditions
Trade is blocked (final_dollars = 0) when: MC p(profit) < 50%, DOT grade = F, Robustness = DO NOT TRADE, direction = HOLD, or capital < $10.
