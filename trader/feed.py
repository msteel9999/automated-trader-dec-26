"""Data feeds. The strategy only ever sees data through a feed.

HistoricalFeed replays data/processed/dataset.csv, in which every row t holds
only information published by the close of day t (see scripts/build_dataset.py).
So as_of(t) == "everything the live engine would have known at the close of t".
"""
from __future__ import annotations

import pandas as pd

from .config import DATASET


class HistoricalFeed:
    def __init__(self, path=DATASET):
        df = pd.read_csv(path, parse_dates=["date"], index_col="date")
        bad = [c for c in df.columns if "fwd" in c]
        if bad:
            raise ValueError(f"forward-looking columns in feature dataset: {bad}")
        self.df = df

    def trading_days(self, start: str, end: str) -> pd.DatetimeIndex:
        return self.df.loc[start:end].index

    def as_of(self, t: pd.Timestamp, lookback: int) -> pd.DataFrame:
        """Rows up to and including t (the last `lookback` of them)."""
        end = self.df.index.searchsorted(t, side="right")
        return self.df.iloc[max(0, end - lookback):end]

    def price(self, t: pd.Timestamp, ticker: str, field: str = "close") -> float:
        return float(self.df.at[t, f"{ticker}_{field}"])
