"""Performance statistics for an engine log."""
from __future__ import annotations

import numpy as np
import pandas as pd


def stats(log: pd.DataFrame, trades: list) -> dict:
    eq = log["equity"]
    r = eq.pct_change().dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    dd = eq / eq.cummax() - 1
    wcols = [c for c in log.columns if c.startswith("w_")]
    exposure = log[wcols].abs().sum(axis=1).mean() if wcols else 0.0
    return {
        "total %": 100 * (eq.iloc[-1] / eq.iloc[0] - 1),
        "CAGR %": 100 * ((eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1),
        "vol %": 100 * r.std() * np.sqrt(252),
        "Sharpe": r.mean() / r.std() * np.sqrt(252) if r.std() > 0 else np.nan,
        "max DD %": 100 * dd.min(),
        "in market %": 100 * exposure,
        "trades": len(trades),
        "costs $": sum(t.cost for t in trades),
    }
