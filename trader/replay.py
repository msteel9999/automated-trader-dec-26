"""Accelerated replay: run the real engine over history, day by day.

  python3 -m trader.replay                    # all strategies, tuning period
  python3 -m trader.replay -s combined_XLE    # one strategy
  python3 -m trader.replay --final-test       # the reserved 30%: run ONCE, at the end

Writes results/<period>/<strategy>_log.csv and _trades.csv, and prints a summary.
"""
from __future__ import annotations

import argparse
import time
from dataclasses import asdict

import pandas as pd

from . import strategy as S
from .broker import SimBroker
from .config import EMERGENCY_STOP, RESULTS, TEST_START, TUNING_END, TUNING_START
from .engine import Engine
from .feed import HistoricalFeed
from .report import stats


def all_strategies() -> list[S.Strategy]:
    return [
        S.BuyHold("SPY"),
        S.BuyHold("XLE"),
        S.PutCall("XLE", "pc_total"),
        S.PutCall("XLE", "pc_etp"),
        S.PutCallSpike("XLE"),
        S.PutCallSpike("XLE", target_vol=0.20),
        S.PutCallSpike("XOP"),
        S.PutCallSpike("SPY"),
        S.PutCallSpike("SPY", target_vol=0.20),
        S.Trend("XLE"),
        S.Positioning("XLE"),
        S.Combined("XLE", target_vol=None),
        S.Combined("XLE", target_vol=0.20),
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("-s", "--strategy", action="append", help="strategy name(s); default all")
    ap.add_argument("--final-test", action="store_true", help="run on the reserved test period")
    ap.add_argument("--no-stop", action="store_true", help="disable the engine's emergency stop")
    args = ap.parse_args()

    if args.final_test:
        period, start, end = "test", TEST_START, None
    else:
        period, start, end = "tuning", TUNING_START, TUNING_END

    feed = HistoricalFeed()
    end = end or str(feed.df.index[-1].date())
    strategies = [s for s in all_strategies() if not args.strategy or s.name in args.strategy]
    out = RESULTS / period
    out.mkdir(parents=True, exist_ok=True)

    print(f"replay period: {period}  {start} -> {end}")
    rows = {}
    for strat in strategies:
        t0 = time.time()
        broker = SimBroker()
        stop = None if (strat.benchmark or args.no_stop) else EMERGENCY_STOP
        engine = Engine(feed, strat, broker, emergency_stop=stop)
        log = engine.run(start, end)
        log.to_csv(out / f"{strat.name}_log.csv")
        pd.DataFrame([asdict(t) for t in broker.trades]).to_csv(out / f"{strat.name}_trades.csv", index=False)
        pd.DataFrame(engine.stop_events).to_csv(out / f"{strat.name}_stops.csv", index=False)
        rows[strat.name] = {**stats(log, broker.trades), "stops": len(engine.stop_events),
                            "secs": time.time() - t0}
    table = pd.DataFrame(rows).T
    print(table.round({"total %": 0, "CAGR %": 1, "vol %": 1, "Sharpe": 2, "max DD %": 1,
                       "in market %": 0, "trades": 0, "costs $": 0, "secs": 1}).to_string())
    table.to_csv(out / "summary.csv")


if __name__ == "__main__":
    main()
