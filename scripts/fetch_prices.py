"""Download full daily OHLCV history from Yahoo Finance for oil ETFs and context series.

Output: data/raw/prices/<ticker>.csv (Date, Open, High, Low, Close, Adj Close, Volume)
"""
from __future__ import annotations

from pathlib import Path

import yfinance as yf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "prices"

TICKERS = {
    # tradeable oil ETFs
    "USO": "United States Oil Fund (WTI front-month futures)",
    "BNO": "United States Brent Oil Fund",
    "XLE": "Energy Select Sector SPDR (large-cap energy equities)",
    "XOP": "S&P Oil & Gas E&P ETF",
    "OIH": "Oil services ETF",
    "UCO": "2x long crude",
    "SCO": "2x short crude",
    # context / features
    "CL=F": "WTI crude front-month futures",
    "BZ=F": "Brent crude front-month futures",
    "^OVX": "CBOE crude oil volatility index (oil-specific options sentiment)",
    "^VIX": "CBOE S&P 500 volatility index",
    "SPY": "S&P 500 ETF (market benchmark)",
    "DX-Y.NYB": "US dollar index",
}
FILENAMES = {"DX-Y.NYB": "DXY"}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for t, desc in TICKERS.items():
        df = yf.download(t, period="max", interval="1d", auto_adjust=False, progress=False, multi_level_index=False)
        if df.empty:
            print(f"  ! {t}: no data")
            continue
        df.index.name = "Date"
        safe = FILENAMES.get(t, t.replace("^", "").replace("=", "_"))
        df.to_csv(OUT / f"{safe}.csv")
        print(f"  {t:6s} {len(df):6d} rows  {df.index[0].date()} -> {df.index[-1].date()}  {desc}")


if __name__ == "__main__":
    main()
