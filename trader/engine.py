"""The trading engine: one daily loop, used both for accelerated replay and live.

Each trading day t:
  1. open : broker fills any orders queued yesterday
  2. close: broker marks positions to the close
  3. strategy sees feed.as_of(t) (only data published by close of t)
     and returns target weights, which the broker queues for the next open

Replay mode walks this loop over historical days as fast as the CPU allows.
Live mode (trader/live.py) runs the same strategy and the same emergency stop
once per trading day, before the open, against the Alpaca paper account.
"""
from __future__ import annotations

import pandas as pd

from .broker import SimBroker
from .config import EMERGENCY_STOP
from .feed import HistoricalFeed
from .strategy import Strategy


def apply_emergency_stop(target: dict[str, float], avg_price: dict[str, float],
                         close: dict[str, float], locked: set[str],
                         stop: float | None) -> tuple[dict[str, float], list[dict]]:
    """Override the strategy if a held position is down `stop` from its average entry.

    A stopped ticker stays locked (target forced to 0) until the strategy itself
    goes flat in it. `locked` is updated in place. Shared by replay and live.
    """
    if not stop:
        return target, []
    target, events = dict(target), []
    for tk in list(locked):
        if not target.get(tk):  # strategy has gone flat itself: release the lock
            locked.discard(tk)
        else:
            target[tk] = 0.0
    for tk, entry in avg_price.items():
        px = close.get(tk)
        if tk not in locked and px is not None and px == px and px < entry * (1 - stop):
            locked.add(tk)
            target[tk] = 0.0
            events.append({"ticker": tk, "entry": entry, "close": px})
    return target, events


class Engine:
    def __init__(self, feed: HistoricalFeed, strategy: Strategy, broker: SimBroker,
                 emergency_stop: float | None = EMERGENCY_STOP):
        self.feed, self.strategy, self.broker = feed, strategy, broker
        self.emergency_stop = emergency_stop
        self.locked: set[str] = set()  # tickers sold by the emergency stop
        self.stop_events: list[dict] = []
        self.log: list[dict] = []

    def _prices(self, t, field) -> dict[str, float]:
        return {tk: self.feed.price(t, tk, field) for tk in self.strategy.tickers}

    def step(self, t: pd.Timestamp) -> None:
        self.broker.on_open(t, self._prices(t, "open"))
        close = self._prices(t, "close")
        equity = self.broker.on_close(close)
        held = self.broker.weights()
        target = self.strategy.target_weights(self.feed.as_of(t, self.strategy.lookback))
        target, events = apply_emergency_stop(target, self.broker.avg_price, close,
                                              self.locked, self.emergency_stop)
        self.stop_events += [{"date": t, **e} for e in events]
        self.broker.set_target(target)
        self.log.append({"date": t, "equity": equity,
                         **{f"w_{k}": v for k, v in held.items()},
                         **{f"target_{k}": v for k, v in target.items()}})

    def run(self, start: str, end: str) -> pd.DataFrame:
        for t in self.feed.trading_days(start, end):
            self.step(t)
        return pd.DataFrame(self.log).set_index("date").fillna(0.0)
