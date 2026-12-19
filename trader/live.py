"""Live paper trading: one run per trading day, BEFORE the US open.

  python3 -m trader.live --check      # test keys, show account, positions, market clock
  python3 -m trader.live --dry-run    # full run, print the orders, send nothing
  python3 -m trader.live              # full run, send orders to the Alpaca paper account

Each run:
  1. refreshes all data and rebuilds the point-in-time dataset
  2. runs the strategy on the latest completed trading day, exactly as the replay does
  3. applies the same emergency stop (lock state kept in data/live/state.json)
  4. cancels this strategy's still-open orders, then sends market DAY orders,
     which Alpaca queues and fills at the open (matching the replay's fills)
  5. appends the decision to data/live/decisions.csv

Run it between about 6am and 9:25am New York time (11am-2:25pm UK) on trading days.
It only touches the strategy's own tickers; other positions in the account are left alone.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from datetime import datetime, timezone

import pandas as pd

from . import strategy as S
from .alpaca import Alpaca, AlpacaError
from .config import EMERGENCY_STOP, MIN_TRADE_WEIGHT, ROOT
from .engine import apply_emergency_stop
from .feed import HistoricalFeed

LIVE_DIR = ROOT / "data" / "live"
STATE = LIVE_DIR / "state.json"
DECISIONS = LIVE_DIR / "decisions.csv"
REFRESH = ["fetch_prices.py", "fetch_cboe_pc.py", "fetch_cftc.py", "fetch_occ.py", "build_dataset.py"]


def live_strategy() -> S.Strategy:
    # Locked rule: put/call fear spike, hold 20 days, volatility-sized, on XLE.
    return S.PutCallSpike("XLE", target_vol=0.20)


def check(api: Alpaca) -> None:
    a, c = api.account(), api.clock()
    print(f"account {a.get('account_number')} status={a['status']} equity=${float(a['equity']):,.2f} "
          f"cash=${float(a['cash']):,.2f} buying_power=${float(a['buying_power']):,.2f}")
    print(f"market open now: {c['is_open']}  next open: {c['next_open']}  next close: {c['next_close']}")
    pos = api.positions()
    print(f"positions: {len(pos)}")
    for p in pos:
        print(f"  {p['symbol']:6s} qty={p['qty']:>8s} avg_entry={float(p['avg_entry_price']):.2f} "
              f"value=${float(p['market_value']):,.2f} P/L=${float(p['unrealized_pl']):,.2f}")
    orders = api.open_orders()
    print(f"open orders: {len(orders)}")
    for o in orders:
        print(f"  {o['symbol']} {o['side']} {o['qty']} {o['type']} {o['time_in_force']} {o['status']}")


def refresh() -> None:
    for script in REFRESH:
        print(f"-- {script}")
        subprocess.run([sys.executable, str(ROOT / "scripts" / script)], check=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="only test keys and show account state")
    ap.add_argument("--dry-run", action="store_true", help="compute orders but do not send them")
    ap.add_argument("--no-refresh", action="store_true", help="skip data download (use existing dataset)")
    ap.add_argument("--force", action="store_true", help="send orders even while the market is open")
    args = ap.parse_args()
    print(f"\n===== trader.live {datetime.now(timezone.utc).isoformat(timespec='seconds')} "
          f"{'check' if args.check else 'dry-run' if args.dry_run else 'LIVE'} =====", flush=True)

    try:
        api = Alpaca()
        if args.check:
            check(api)
            return
        clock = api.clock()
    except AlpacaError as e:
        sys.exit(f"ERROR: {e}")

    if clock["is_open"] and not (args.force or args.dry_run):
        sys.exit("Market is open now: orders would fill at today's prices, not at the open the "
                 "replay assumes. Run before 9:25am ET, or pass --force.")

    if not args.no_refresh:
        refresh()

    strat = live_strategy()
    feed = HistoricalFeed()
    t = feed.df.index[-1]
    age = (pd.Timestamp(clock["next_open"][:10]) - t).days
    if age > 5:
        sys.exit(f"Dataset ends {t.date()}, {age} days before the next open: data refresh failed?")
    hist = feed.as_of(t, strat.lookback)
    target = strat.target_weights(hist)

    # Emergency stop, with lock state persisted between runs.
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    state = json.loads(STATE.read_text()) if STATE.exists() else {"locked": []}
    locked = set(state["locked"])
    positions = {p["symbol"]: p for p in api.positions()}
    avg = {tk: float(positions[tk]["avg_entry_price"]) for tk in strat.tickers if tk in positions}
    close = {tk: feed.price(t, tk, "close") for tk in strat.tickers}
    target, events = apply_emergency_stop(target, avg, close, locked, EMERGENCY_STOP)
    for e in events:
        print(f"!! EMERGENCY STOP {e['ticker']}: close {e['close']:.2f} vs entry {e['entry']:.2f}")

    account = api.account()
    equity = float(account["equity"])
    orders = []
    for tk in strat.tickers:
        px = close[tk]
        # Fractional shares (Alpaca allows them on market DAY orders, queued pre-open).
        want = math.floor(target.get(tk, 0.0) * equity / px * 1e4) / 1e4
        have = float(positions[tk]["qty"]) if tk in positions else 0.0
        delta = round(want - have, 4)
        small = abs(delta) * px < MIN_TRADE_WEIGHT * equity and want != 0 and have != 0
        if delta and not small:
            orders.append((tk, abs(delta), "buy" if delta > 0 else "sell"))
        print(f"{tk}: data as of {t.date()} close {px:.2f}  target weight {target.get(tk, 0):.2f}  "
              f"hold {have} -> want {want} shares" + ("  (change too small, skipped)" if small else ""))

    print(f"equity ${equity:,.2f}  orders: {orders or 'none'}")
    sent = []
    if not args.dry_run:
        for o in api.open_orders():
            if o["symbol"] in strat.tickers:
                api.cancel(o["id"])
                print(f"cancelled stale order {o['symbol']} {o['side']} {o['qty']}")
        for tk, qty, side in orders:
            r = api.market_order(tk, qty, side)
            sent.append(r["id"])
            print(f"sent {side} {qty} {tk}: order {r['id']} status {r['status']}")
        STATE.write_text(json.dumps({"locked": sorted(locked)}))

    row = {"run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "data_date": t.date(),
           "strategy": strat.name, "equity": equity, "dry_run": args.dry_run,
           **{f"target_{k}": v for k, v in target.items()},
           "orders": ";".join(f"{s} {q} {tk}" for tk, q, s in orders), "order_ids": ";".join(sent),
           "stops": ";".join(e["ticker"] for e in events)}
    pd.DataFrame([row]).to_csv(DECISIONS, mode="a", header=not DECISIONS.exists(), index=False)


if __name__ == "__main__":
    main()
