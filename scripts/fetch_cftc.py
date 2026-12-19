"""Download CFTC Commitments of Traders (disaggregated, futures only) for NYMEX WTI crude.

Weekly, 2006 -> latest. Positions are as of Tuesday; the report is released the
following Friday at 3:30pm ET (build_dataset.py applies that delay).

Output: data/raw/cftc_wti.csv
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "cftc_wti.csv"
URL = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
WTI_CODE = "067651"  # CRUDE OIL, LIGHT SWEET - NYMEX
FIELDS = {
    "report_date_as_yyyy_mm_dd": "report_date",
    "open_interest_all": "open_interest",
    "m_money_positions_long_all": "mm_long",
    "m_money_positions_short_all": "mm_short",
    "prod_merc_positions_long": "producer_long",
    "prod_merc_positions_short": "producer_short",
    "swap_positions_long_all": "swap_long",
    "swap__positions_short_all": "swap_short",
}


def main() -> None:
    q = urllib.parse.urlencode({
        "$select": ",".join(FIELDS),
        "$where": f"cftc_contract_market_code='{WTI_CODE}'",
        "$order": "report_date_as_yyyy_mm_dd ASC",
        "$limit": 50000,
    })
    req = urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        rows = json.load(r)
    df = pd.DataFrame(rows).rename(columns=FIELDS)
    df["report_date"] = pd.to_datetime(df["report_date"]).dt.date
    for c in df.columns.drop("report_date"):
        df[c] = pd.to_numeric(df[c])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"wrote {OUT.relative_to(ROOT)}: {len(df)} weeks {df.report_date.min()} -> {df.report_date.max()}")


if __name__ == "__main__":
    main()
