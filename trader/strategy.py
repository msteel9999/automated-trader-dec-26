"""Strategies: pure functions from history (rows <= today) to target weights.

No downloads, no broker calls, no dates hard-coded: the same object runs in
replay and live. `history` is a DataFrame from the feed whose last row is today.

Defaults are round, untuned numbers. Tune only on the tuning period.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


class Strategy:
    name = "base"
    tickers: tuple[str, ...] = ("XLE",)
    lookback = 260  # rows of history needed
    benchmark = False

    def target_weights(self, history: pd.DataFrame) -> dict[str, float]:
        raise NotImplementedError


# ---------- signals (each returns a value for the last row, or nan) ----------

def zscore_last(s: pd.Series, short: int, long: int) -> float:
    """Recent average vs its longer-run normal, in standard deviations."""
    s = s.dropna()
    if len(s) < long + short:
        return np.nan
    recent = s.iloc[-short:].mean()
    base = s.iloc[-long - short:-short]
    sd = base.std()
    return float((recent - base.mean()) / sd) if sd > 0 else np.nan


def pc_fear(h: pd.DataFrame, ratio="pc_total", short=5, long=120) -> float:
    """Put/call fear spike: + means more puts than usual (contrarian bullish)."""
    return zscore_last(np.log(h[ratio]), short, long)


def above_ma(h: pd.DataFrame, col: str, n: int) -> float:
    s = h[col].dropna()
    if len(s) < n:
        return np.nan
    return float(s.iloc[-1] > s.iloc[-n:].mean())


def cot_crowding(h: pd.DataFrame, weeks=156) -> float:
    """Managed-money net long vs the last ~3 years. + means crowded long (bearish)."""
    s = h["cot_mm_net"].dropna()
    n = weeks * 5
    if len(s) < n:
        return np.nan
    w = s.iloc[-n:]
    return float((w.iloc[-1] - w.mean()) / w.std())


def realized_vol(h: pd.DataFrame, ticker: str, n=20) -> float:
    r = h[f"{ticker}_close"].pct_change().iloc[-n:]
    return float(r.std() * np.sqrt(252))


# ---------- strategies ----------

class BuyHold(Strategy):
    benchmark = True  # benchmarks run without the engine's emergency stop

    def __init__(self, ticker="XLE"):
        self.tickers, self.name, self.lookback = (ticker,), f"buyhold_{ticker}", 1

    def target_weights(self, h):
        return {self.tickers[0]: 1.0}


class PutCall(Strategy):
    """Long when put/call fear is above normal; cash otherwise."""
    def __init__(self, ticker="XLE", ratio="pc_total", short=5, long=120, entry=0.0):
        self.tickers, self.ratio, self.short, self.long, self.entry = (ticker,), ratio, short, long, entry
        self.name = f"putcall_{ratio}_{ticker}"
        self.lookback = long + short + 5

    def target_weights(self, h):
        z = pc_fear(h, self.ratio, self.short, self.long)
        return {self.tickers[0]: 1.0 if z > self.entry else 0.0}


class PutCallSpike(Strategy):
    """Long for `hold` days after a strong put/call fear spike (z > entry); cash otherwise.

    Matches the signal's horizon: fear predicts ~20-day returns, so hold that long
    instead of flipping daily. Chosen on the tuning period from 8 variants
    (entry 0.5/1.0 x hold 10/20 x pc_total/pc_etp).
    """
    def __init__(self, ticker="XLE", ratio="pc_total", short=5, long=120, entry=1.0, hold=20,
                 target_vol: float | None = None):
        self.tickers, self.ratio, self.short, self.long = (ticker,), ratio, short, long
        self.entry, self.hold, self.target_vol = entry, hold, target_vol
        self.name = f"pcspike_{ratio}_{ticker}" + ("_voltgt" if target_vol else "")
        self.lookback = long + short + hold + 5

    def target_weights(self, h):
        s = np.log(h[self.ratio])
        recent = s.rolling(self.short).mean()
        base = s.shift(self.short).rolling(self.long)
        z = (recent - base.mean()) / base.std()
        spiked = bool((z.iloc[-self.hold:] > self.entry).any())
        w = 1.0 if spiked else 0.0
        if w and self.target_vol:
            # Hold less when the ETF is swinging hard: aim for target_vol annualized.
            vol = realized_vol(h, self.tickers[0])
            if vol > 0:
                w = min(1.0, self.target_vol / vol)
        return {self.tickers[0]: w}


class Trend(Strategy):
    """Long when the ETF is above its 200-day moving average."""
    def __init__(self, ticker="XLE", ma=200):
        self.tickers, self.ma, self.name, self.lookback = (ticker,), ma, f"trend{ma}_{ticker}", ma + 5

    def target_weights(self, h):
        return {self.tickers[0]: above_ma(h, f"{self.tickers[0]}_close", self.ma) or 0.0}


class Positioning(Strategy):
    """Oil-specific: long unless hedge funds are crowded long in WTI futures."""
    def __init__(self, ticker="XLE", weeks=156, limit=1.0):
        self.tickers, self.weeks, self.limit = (ticker,), weeks, limit
        self.name, self.lookback = f"cot_{ticker}", weeks * 5 + 5

    def target_weights(self, h):
        z = cot_crowding(h, self.weeks)
        return {self.tickers[0]: 0.0 if z > self.limit else 1.0}


class Combined(Strategy):
    """Equal-weight vote of put/call, trend and positioning; optional vol targeting.

    weight = average of the three 0/1 signals (so 0, 1/3, 2/3 or 1), then scaled
    down when the ETF's recent volatility is above target_vol.
    """
    def __init__(self, ticker="XLE", ratio="pc_total", target_vol: float | None = 0.20):
        self.tickers, self.ratio, self.target_vol = (ticker,), ratio, target_vol
        self.parts = [PutCallSpike(ticker, ratio), Trend(ticker), Positioning(ticker)]
        self.lookback = max(p.lookback for p in self.parts)
        self.name = f"combined_{ticker}" + ("_voltgt" if target_vol else "")

    def target_weights(self, h):
        t = self.tickers[0]
        w = float(np.mean([p.target_weights(h)[t] for p in self.parts]))
        if self.target_vol and w > 0:
            vol = realized_vol(h, t)
            if vol > 0:
                w *= min(1.0, self.target_vol / vol)
        return {t: w}
