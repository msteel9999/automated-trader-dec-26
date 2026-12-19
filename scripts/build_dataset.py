"""Merge all raw sources into one point-in-time daily table.

Rule: row t contains only information that was actually published by the close
of trading day t. Publication delays are applied here, so the engine can simply
use rows <= t.
  * Prices (Yahoo)            same day
  * CBOE put/call (daily)     +1 trading day  (not out by 11pm ET same day)
  * OCC per-symbol volume     +1 trading day  (same reason)
  * CFTC positioning          Tuesday data, released Friday 3:30pm ET -> usable
                              from the first trading day >= report_date + 4 days
                              (one day conservative, covers holiday delays)

Input : data/raw/{cboe_pc.csv, cftc_wti.csv, occ_volume.csv, prices/*.csv}
Output: data/processed/dataset.csv   features, one row per trading day from 2006-11-01
        data/processed/targets.csv   forward returns for research only; the engine never reads it

Feature columns
  <T>_open, <T>_close   dividend/split-adjusted open and close for each ticker
  pc_<product>          CBOE put/call volume ratio (total, equity, index, etp, vix)
  pcoi_<product>        CBOE put/call open-interest ratio (Oct 2019+)
  cot_mm_net            managed-money net long / open interest, WTI futures
  cot_prod_net          producer net long / open interest
  occ_<S>_pc_cust       OCC customer-only put/call ratio for symbol S (Dec 2024+)
  occ_<S>_pc_all        OCC all-account put/call ratio
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROC = ROOT / "data" / "processed"
PRODUCTS = ["total", "equity", "index", "etp", "vix"]
START = "2006-11-01"  # start of CBOE's consistent (non-archive) series
CALENDAR = "SPY"      # trading-day calendar


def load_prices() -> pd.DataFrame:
    cols = {}
    for f in sorted((RAW / "prices").glob("*.csv")):
        px = pd.read_csv(f, parse_dates=["Date"], index_col="Date")
        adj = px["Adj Close"] / px["Close"]
        cols[f"{f.stem}_open"] = px["Open"] * adj
        cols[f"{f.stem}_close"] = px["Adj Close"]
        cols[f"{f.stem}_volume"] = px["Volume"]
    return pd.DataFrame(cols)


def ratio(put: pd.Series, call: pd.Series) -> pd.Series:
    return put / call.where(call > 0)


def main() -> None:
    px = load_prices()
    days = px.index[px[f"{CALENDAR}_close"].notna() & (px.index >= START)]
    df = px.reindex(days)

    # CBOE: shift by one trading day after aligning to the calendar.
    pc = pd.read_csv(RAW / "cboe_pc.csv", parse_dates=["date"], index_col="date")
    cboe = pd.DataFrame({f"pc_{p}": ratio(pc[f"{p}_put"], pc[f"{p}_call"]) for p in PRODUCTS})
    for p in PRODUCTS:
        cboe[f"pcoi_{p}"] = ratio(pc[f"{p}_oi_put"], pc[f"{p}_oi_call"])
    df = df.join(cboe.reindex(days).shift(1))

    # OCC per-symbol volume, same one-day delay.
    occ = pd.read_csv(RAW / "occ_volume.csv", parse_dates=["date"])
    for s, g in occ.groupby("symbol"):
        g = g.set_index("date")
        o = pd.DataFrame({f"occ_{s}_pc_cust": ratio(g.cust_put, g.cust_call),
                          f"occ_{s}_pc_all": ratio(g.all_put, g.all_call)})
        df = df.join(o.reindex(days).shift(1))

    # CFTC: as-of join on the date the report became usable.
    cot = pd.read_csv(RAW / "cftc_wti.csv", parse_dates=["report_date"])
    cot["usable"] = cot.report_date + pd.Timedelta(days=4)
    cot["cot_mm_net"] = (cot.mm_long - cot.mm_short) / cot.open_interest
    cot["cot_prod_net"] = (cot.producer_long - cot.producer_short) / cot.open_interest
    left = pd.DataFrame({"date": days})
    merged = pd.merge_asof(left, cot[["usable", "cot_mm_net", "cot_prod_net"]].sort_values("usable"),
                           left_on="date", right_on="usable", direction="backward")
    df["cot_mm_net"] = merged["cot_mm_net"].to_numpy()
    df["cot_prod_net"] = merged["cot_prod_net"].to_numpy()

    df = df[df.pc_total.notna()]
    df.index.name = "date"
    PROC.mkdir(parents=True, exist_ok=True)
    df.to_csv(PROC / "dataset.csv", float_format="%.6g")

    tg = pd.DataFrame(index=df.index)
    for t in ["XLE", "XOP", "OIH", "USO", "SPY"]:
        c = df[f"{t}_close"]
        for n in (1, 5, 20):
            tg[f"{t}_fwd{n}"] = c.shift(-n) / c - 1
    tg.to_csv(PROC / "targets.csv", float_format="%.6g")

    print(f"wrote dataset.csv: {len(df)} rows x {df.shape[1]} cols, {df.index[0].date()} -> {df.index[-1].date()}")
    print("first valid date per feature group:")
    for c in ["XLE_close", "pc_total", "pcoi_total", "cot_mm_net", "occ_XLE_pc_cust", "DXY_close"]:
        print(f"  {c:18s} {df[c].first_valid_index().date()}  last {df[c].last_valid_index().date()}")


if __name__ == "__main__":
    main()
