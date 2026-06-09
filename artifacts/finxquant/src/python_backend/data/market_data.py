"""
data/market_data.py
-------------------
Resilient market data layer for FINxQUANT.

Key upgrades vs. v1:
  • Regex-based crypto detection — handles any /USD, /USDT, /BTC pair dynamically.
  • Stock session awareness — checks market clock; falls back to daily bars when
    equities are closed instead of throwing "0 bars (market may be closed)".
  • Exponential lookback widening — if the primary window returns 0 rows, the
    fetcher automatically expands to 5d → 30d → 90d before giving up.
  • Ishikawa-structured warning logging — every zero-bar event is tagged with
    CAUSE / CONTEXT / VECTOR so upstream quant modules know what to do.
  • All outputs are plain pandas DataFrames; callers (Kelly, Monte Carlo, etc.)
    receive a guaranteed non-None frame (empty means "no data at all").
"""

from __future__ import annotations

import re
import time
import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional

from alpaca.data.historical import StockHistoricalDataClient, CryptoHistoricalDataClient
from alpaca.data.live import StockDataStream, CryptoDataStream
from alpaca.data.requests import (
    StockBarsRequest,
    CryptoBarsRequest,
    StockLatestQuoteRequest,
    StockLatestBarRequest,
    StockSnapshotRequest,
    CryptoLatestQuoteRequest,
    CryptoLatestBarRequest,
    CryptoSnapshotRequest,
)
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

import pandas as pd

logger = logging.getLogger(__name__)

# ── Symbol helpers ─────────────────────────────────────────────────────────────

_CRYPTO_PATTERN = re.compile(
    r"""
    # slash-separated pairs:   BTC/USD, ETH/USDT, DOGE/USD
    ^[A-Z0-9]{2,10}/[A-Z]{2,5}$
    |
    # no-slash crypto suffixes: BTCUSD, ETHUSD, SOLUSD, DOGEUSDT
    ^[A-Z]{2,8}(USD[TC]?|BTC|ETH)$
    """,
    re.VERBOSE | re.IGNORECASE,
)

_STOCK_PATTERN = re.compile(r"^[A-Z]{1,5}$")

_TIMEFRAME_MAP: dict[str, TimeFrame] = {
    "1Min":  TimeFrame.Minute,
    "5Min":  TimeFrame(5,  TimeFrameUnit.Minute),
    "15Min": TimeFrame(15, TimeFrameUnit.Minute),
    "30Min": TimeFrame(30, TimeFrameUnit.Minute),
    "1Hour": TimeFrame.Hour,
    "4Hour": TimeFrame(4,  TimeFrameUnit.Hour),
    "1Day":  TimeFrame.Day,
    "1Week": TimeFrame.Week,
}

_LOOKBACK_LADDER = [1, 5, 30, 90]


def _is_crypto(symbol: str) -> bool:
    """
    Dynamically determine asset class from the ticker string.

    Accepts slash-separated pairs (BTC/USD) and no-slash forms (BTCUSD).
    Plain equity tickers (AAPL, NVDA, TSLA) return False.
    """
    s = symbol.strip().upper()
    if "/" in s:
        return True
    if _STOCK_PATTERN.fullmatch(s):
        return False
    return bool(_CRYPTO_PATTERN.fullmatch(s))


def _stock_symbol(symbol: str) -> str:
    """Strip '/' — stock API wants 'AAPL', not 'AAPL/USD'."""
    return symbol.replace("/", "").upper()


def _crypto_symbol(symbol: str) -> str:
    """
    Crypto Historical client expects 'BTC/USD' not 'BTCUSD'.
    If the symbol already has a '/', pass it through.
    Otherwise try to insert '/' before the quote currency.
    """
    s = symbol.strip().upper()
    if "/" in s:
        return s
    for quote in ("USDT", "USD", "BTC", "ETH"):
        if s.endswith(quote):
            base = s[: -len(quote)]
            return f"{base}/{quote}"
    return s


# ── Ishikawa-structured logger ─────────────────────────────────────────────────

def _ishikawa_warn(sym: str, cause: str, context: str, vector: str, action: str) -> None:
    logger.warning(
        "[ISHIKAWA·ZERO-BAR] SYM=%s | CAUSE=%s | CONTEXT=%s | VECTOR=%s | ACTION=%s",
        sym, cause, context, vector, action,
    )


# ── Main class ────────────────────────────────────────────────────────────────

class MarketData:
    """
    Unified, resilient market data client for equities and crypto.

    Parameters
    ----------
    api_key    : str
    secret_key : str
    trading_client : optional AlpacaClient — used only for session clock checks.
    """

    def __init__(
        self,
        api_key: str,
        secret_key: str,
        trading_client=None,
    ) -> None:
        self.api_key      = api_key
        self.secret_key   = secret_key
        self._trading     = trading_client    # AlpacaClient instance (optional)
        self._stock_hist  = StockHistoricalDataClient(api_key, secret_key)
        self._crypto_hist = CryptoHistoricalDataClient(api_key, secret_key)
        self._stream      = None

    # ── Session helpers ────────────────────────────────────────────────────────

    def _is_market_open(self) -> bool:
        """Check equity session. Returns True if open, False if closed/unknown."""
        try:
            if self._trading and hasattr(self._trading, "get_clock"):
                return self._trading.get_clock().is_open
        except Exception as exc:
            logger.debug("Clock check failed (assuming closed): %s", exc)
        return False

    # ── Core bar fetchers (single attempt) ─────────────────────────────────────

    def _fetch_stock_bars(
        self,
        symbol: str,
        timeframe: TimeFrame,
        start: datetime,
        end: datetime,
        feed: str = "sip",
    ) -> pd.DataFrame:
        sym = _stock_symbol(symbol)
        req = StockBarsRequest(
            symbol_or_symbols=sym,
            timeframe=timeframe,
            start=start,
            end=end,
            feed=feed,
        )
        bars = self._stock_hist.get_stock_bars(req)
        df = bars.df
        return df if df is not None else pd.DataFrame()

    def _fetch_crypto_bars(
        self,
        symbol: str,
        timeframe: TimeFrame,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        sym = _crypto_symbol(symbol)
        req = CryptoBarsRequest(
            symbol_or_symbols=sym,
            timeframe=timeframe,
            start=start,
            end=end,
        )
        bars = self._crypto_hist.get_crypto_bars(req)
        df = bars.df
        return df if df is not None else pd.DataFrame()

    # ── Resilient historical bars (public API) ─────────────────────────────────

    def get_historical_bars(
        self,
        symbol: str,
        timeframe: TimeFrame | str,
        start: datetime,
        end: Optional[datetime] = None,
    ) -> pd.DataFrame:
        """
        Fetch OHLCV bars as a pandas DataFrame with full resilience.

        Resilience chain:
          1. Detect asset class dynamically (regex, not static set).
          2. For stocks: check market session; if closed, silently switch to
             daily timeframe so the scan pipeline always has data.
          3. If primary window returns 0 rows, apply exponential lookback
             widening (1d → 5d → 30d → 90d) and retry.
          4. Log every zero-bar event with Ishikawa cause/context/vector tags.
          5. Returns an empty DataFrame (never raises) on total failure so
             callers (Kelly, Monte Carlo) degrade gracefully.

        Parameters
        ----------
        symbol    : 'AAPL', 'BTC/USD', 'BTCUSD', etc.
        timeframe : TimeFrame instance or string key ('1Min', '5Min', …)
        start     : datetime — beginning of requested range
        end       : datetime — defaults to now(UTC)
        """
        if isinstance(timeframe, str):
            tf = _TIMEFRAME_MAP.get(timeframe, TimeFrame.Minute)
        else:
            tf = timeframe

        end = end or datetime.now(timezone.utc)
        crypto = _is_crypto(symbol)
        sym_display = symbol.upper()

        # ── Stock session awareness ───────────────────────────────────────────
        effective_tf = tf
        if not crypto:
            market_open = self._is_market_open()
            if not market_open:
                logger.info(
                    "[MarketData] %s — equity market closed; switching to daily bars for scan.",
                    sym_display,
                )
                effective_tf = TimeFrame.Day
                # Widen start to at least 30 days so we always get daily bars
                min_start = datetime.now(timezone.utc) - timedelta(days=30)
                if start > min_start:
                    start = min_start

        # ── Lookback-widening retry loop ───────────────────────────────────────
        base_days = max(1, int((end - start).total_seconds() / 86400))
        ladder    = sorted(set([base_days] + _LOOKBACK_LADDER))

        for days in ladder:
            window_start = datetime.now(timezone.utc) - timedelta(days=days)
            window_start = min(window_start, start)

            try:
                if crypto:
                    df = self._fetch_crypto_bars(symbol, effective_tf, window_start, end)
                else:
                    df = self._fetch_stock_bars(symbol, effective_tf, window_start, end)

                if df is not None and not df.empty:
                    logger.info(
                        "[MarketData] %s — fetched %d bars (window=%dd, tf=%s)",
                        sym_display, len(df), days, effective_tf,
                    )
                    return self._forward_fill(df, effective_tf)

                _ishikawa_warn(
                    sym  = sym_display,
                    cause= "ZERO_BARS_RETURNED",
                    context=f"window={days}d tf={effective_tf} crypto={crypto}",
                    vector= "DATA_PIPELINE · INGESTION",
                    action= f"WIDENING_LOOKBACK to next ladder step",
                )
                time.sleep(0.3)

            except Exception as exc:
                _ishikawa_warn(
                    sym  = sym_display,
                    cause= "FETCH_EXCEPTION",
                    context=str(exc)[:200],
                    vector= "DATA_PIPELINE · TRANSPORT",
                    action= f"RETRY window={days}d",
                )
                time.sleep(0.5)

        # Total failure — return empty frame so callers degrade gracefully
        _ishikawa_warn(
            sym    = sym_display,
            cause  = "ALL_LOOKBACKS_EXHAUSTED",
            context= f"ladder={ladder}",
            vector = "DATA_PIPELINE · QUANT_INPUT",
            action = "RETURNING_EMPTY_FRAME — Monte Carlo will reduce significance",
        )
        logger.error(
            "[MarketData] %s — no bars after %d lookback attempts. "
            "Returning empty DataFrame; quant significance will be penalised.",
            sym_display, len(ladder),
        )
        return pd.DataFrame()

    # ── Gap fill ──────────────────────────────────────────────────────────────

    @staticmethod
    def _forward_fill(df: pd.DataFrame, tf: TimeFrame) -> pd.DataFrame:
        """Forward-fill minor gaps (weekends, halts). Skips if rule is unparseable."""
        resample_rule = getattr(tf, "value", None)
        if resample_rule and isinstance(resample_rule, str):
            try:
                df = df.resample(resample_rule).ffill()
            except Exception:
                pass
        return df

    # ── Latest bar / quote / snapshot ─────────────────────────────────────────

    def get_latest_bar(self, symbol: str):
        try:
            if _is_crypto(symbol):
                sym = _crypto_symbol(symbol)
                req = CryptoLatestBarRequest(symbol_or_symbols=sym)
                return self._crypto_hist.get_crypto_latest_bar(req).get(sym)
            sym = _stock_symbol(symbol)
            req = StockLatestBarRequest(symbol_or_symbols=sym)
            return self._stock_hist.get_stock_latest_bar(req).get(sym)
        except Exception as exc:
            logger.debug("get_latest_bar(%s) failed: %s", symbol, exc)
            return None

    def get_latest_quote(self, symbol: str):
        try:
            if _is_crypto(symbol):
                sym = _crypto_symbol(symbol)
                req = CryptoLatestQuoteRequest(symbol_or_symbols=sym)
                return self._crypto_hist.get_crypto_latest_quote(req).get(sym)
            sym = _stock_symbol(symbol)
            req = StockLatestQuoteRequest(symbol_or_symbols=sym)
            return self._stock_hist.get_stock_latest_quote(req).get(sym)
        except Exception as exc:
            logger.debug("get_latest_quote(%s) failed: %s", symbol, exc)
            return None

    def get_snapshot(self, symbol: str):
        try:
            if _is_crypto(symbol):
                sym = _crypto_symbol(symbol)
                req = CryptoSnapshotRequest(symbol_or_symbols=sym)
                return self._crypto_hist.get_crypto_snapshot(req).get(sym)
            sym = _stock_symbol(symbol)
            req = StockSnapshotRequest(symbol_or_symbols=sym)
            return self._stock_hist.get_stock_snapshot(req).get(sym)
        except Exception as exc:
            logger.debug("get_snapshot(%s) failed: %s", symbol, exc)
            return None

    # ── WebSocket subscriptions ────────────────────────────────────────────────

    def subscribe_bars(
        self,
        symbols: List[str],
        timeframe: str,
        callback: Callable,
    ) -> None:
        use_crypto = all(_is_crypto(s) for s in symbols)
        normed     = [_crypto_symbol(s) if _is_crypto(s) else _stock_symbol(s) for s in symbols]

        if use_crypto:
            self._stream = CryptoDataStream(self.api_key, self.secret_key)
            self._stream.subscribe_bars(callback, *normed)
        else:
            self._stream = StockDataStream(self.api_key, self.secret_key)
            self._stream.subscribe_bars(callback, *normed)

        logger.info("Subscribed to %s bars: %s", timeframe, normed)
        self._stream.run()

    def subscribe_quotes(self, symbols: List[str], callback: Callable) -> None:
        use_crypto = all(_is_crypto(s) for s in symbols)
        normed     = [_crypto_symbol(s) if _is_crypto(s) else _stock_symbol(s) for s in symbols]

        if use_crypto:
            self._stream = CryptoDataStream(self.api_key, self.secret_key)
            self._stream.subscribe_quotes(callback, *normed)
        else:
            self._stream = StockDataStream(self.api_key, self.secret_key)
            self._stream.subscribe_quotes(callback, *normed)

        logger.info("Subscribed to quotes: %s", normed)
        self._stream.run()

    def stop_stream(self) -> None:
        if self._stream:
            self._stream.stop()
            logger.info("Market data stream stopped.")
