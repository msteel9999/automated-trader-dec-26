"""Brokers. The engine sends target weights after the close; the broker fills
them at the next session's open.

SimBroker: fills at the next day's (adjusted) open, charging COST_BPS per side.
Live paper trading will use an Alpaca broker with the same interface
(set_target / on_open / on_close), submitting market-on-open orders.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .config import COST_BPS, MIN_TRADE_WEIGHT, STARTING_CASH


@dataclass
class Trade:
    date: pd.Timestamp
    ticker: str
    shares: float
    price: float
    cost: float


@dataclass
class SimBroker:
    cash: float = STARTING_CASH
    cost_bps: float = COST_BPS
    min_trade_weight: float = MIN_TRADE_WEIGHT
    whole_shares: bool = False  # live orders are whole shares; matters for small accounts
    positions: dict[str, float] = field(default_factory=dict)  # ticker -> shares
    avg_price: dict[str, float] = field(default_factory=dict)  # ticker -> average entry price
    trades: list[Trade] = field(default_factory=list)
    _target: dict[str, float] | None = None
    _last_close: dict[str, float] = field(default_factory=dict)

    def set_target(self, weights: dict[str, float]) -> None:
        """Queue target portfolio weights (fraction of equity) for the next open."""
        self._target = {k: v for k, v in weights.items() if v}

    def equity(self, prices: dict[str, float]) -> float:
        return self.cash + sum(sh * prices.get(t, self._last_close.get(t, 0.0))
                               for t, sh in self.positions.items())

    def on_open(self, t: pd.Timestamp, open_px: dict[str, float]) -> None:
        if self._target is None:
            return
        target, self._target = self._target, None
        eq = self.equity(open_px)
        for tk in sorted(set(target) | set(self.positions)):
            px = open_px.get(tk)
            if px is None or not px == px:  # missing / NaN: can't trade it today
                continue
            want = target.get(tk, 0.0) * eq / px
            if self.whole_shares:
                want = float(int(want))  # round toward zero, as the live runner does
            have = self.positions.get(tk, 0.0)
            # Skip small rebalances, but always allow fully entering/exiting a position.
            if abs(want - have) * px < self.min_trade_weight * eq and want != 0 and have != 0:
                continue
            delta = want - have
            if abs(delta) < 1e-9:
                continue
            cost = abs(delta) * px * self.cost_bps / 1e4
            self.cash -= delta * px + cost
            if want * delta > 0:  # adding to a position (or opening one): update average entry
                self.avg_price[tk] = (have * self.avg_price.get(tk, px) + delta * px) / want
            self.positions[tk] = want
            if abs(want) < 1e-9:
                del self.positions[tk]
                self.avg_price.pop(tk, None)
            self.trades.append(Trade(t, tk, delta, px, cost))

    def on_close(self, close_px: dict[str, float]) -> float:
        self._last_close.update({k: v for k, v in close_px.items() if v == v})
        return self.equity(self._last_close)

    def weights(self) -> dict[str, float]:
        eq = self.equity(self._last_close)
        return {t: sh * self._last_close[t] / eq for t, sh in self.positions.items()}
