"""Download CBOE daily put/call volume history (2003 -> today).

Sources (all free, no key):
  * Archive CSVs   cdn.cboe.com/resources/options/volume_and_call_put_ratios/*.csv
      - *archive.csv : Oct 2003 -> Jun 2012
      - *pc.csv      : Nov 2006 -> Oct 2019 (preferred where they overlap)
  * Daily JSON     cdn.cboe.com/data/us/options/market_statistics/daily/<date>_daily_options
      - Oct 2019 -> latest session; cached one file per day in data/raw/cboe_daily/

Output: data/raw/cboe_pc.csv, one row per date, columns
  <product>_call, <product>_put   for product in total, equity, index, etp, vix
  plus <product>_oi_call / _oi_put (open interest, JSON era only).

Note: CBOE changed definitions on 2012-06-11 (equity/index volume exclude ETPs
after that date), so ratios have a level shift there.
"""
from __future__ import annotations

import csv
import io
import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
DAILY_DIR = RAW / "cboe_daily"
OUT = RAW / "cboe_pc.csv"

CSV_BASE = "https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/"
JSON_URL = "https://cdn.cboe.com/data/us/options/market_statistics/daily/{d}_daily_options"
UA = {"User-Agent": "Mozilla/5.0"}

# product -> archive files, oldest first (later files override earlier ones)
CSV_FILES = {
    "total": ["totalpcarchive.csv", "totalpc.csv"],
    "equity": ["equitypcarchive.csv", "equitypc.csv"],
    "index": ["indexpcarchive.csv", "indexpc.csv"],
    "etp": ["etppc.csv"],
    "vix": ["vixpc.csv"],
}
JSON_SECTIONS = {
    "total": "SUM OF ALL PRODUCTS",
    "equity": "EQUITY OPTIONS",
    "index": "INDEX OPTIONS",
    "etp": "EXCHANGE TRADED PRODUCTS",
    "vix": "CBOE VOLATILITY INDEX (VIX)",
}
PRODUCTS = list(CSV_FILES)


def get(url: str) -> bytes | None:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):  # holiday / not yet published
            return None
        raise


def parse_date(s: str) -> date:
    m, d, y = (int(x) for x in s.strip().split("/"))
    return date(y, m, d)


def parse_csv(text: str) -> dict[date, tuple[int, int]]:
    """Return {date: (call_volume, put_volume)} from one CBOE archive CSV."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines)
                 if ln.split(",")[0].strip().lower() in ("date", "trade_date"))
    rows = list(csv.reader(io.StringIO("\n".join(lines[start:]))))
    header = [h.strip().lower() for h in rows[0]]
    ci = next(i for i, h in enumerate(header) if "call" in h and "ratio" not in h and "put/call" not in h)
    pi = next(i for i, h in enumerate(header) if "put" in h and "ratio" not in h and "put/call" not in h)
    out = {}
    for r in rows[1:]:
        if len(r) <= max(ci, pi) or not r[0].strip():
            continue
        try:
            out[parse_date(r[0])] = (int(float(r[ci])), int(float(r[pi])))
        except ValueError:
            continue
    return out


def fetch_day(d: date) -> dict | None:
    path = DAILY_DIR / f"{d.isoformat()}.json"
    if path.exists():
        txt = path.read_text()
        return json.loads(txt) if txt.strip() else None
    raw = get(JSON_URL.format(d=d.isoformat()))
    # Cache misses for days older than a week (holidays); recent misses may just be unpublished.
    if raw is None:
        if d < date.today() - timedelta(days=7):
            path.write_text("")
        return None
    path.write_bytes(raw)
    return json.loads(raw)


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    table: dict[date, dict[str, int]] = {}

    for product, files in CSV_FILES.items():
        for fname in files:
            raw = get(CSV_BASE + fname)
            if raw is None:
                print(f"  ! missing {fname}", file=sys.stderr)
                continue
            rows = parse_csv(raw.decode("latin-1"))
            print(f"  {fname:22s} {len(rows):5d} rows  {min(rows)} -> {max(rows)}")
            for d, (c, p) in rows.items():
                table.setdefault(d, {}).update({f"{product}_call": c, f"{product}_put": p})

    last_csv = max(d for d, v in table.items() if "total_call" in v)
    days = [last_csv + timedelta(days=i) for i in range(1, (date.today() - last_csv).days + 1)]
    days = [d for d in days if d.weekday() < 5]
    print(f"  daily JSON: {len(days)} weekdays {days[0]} -> {days[-1]} (cached in {DAILY_DIR.relative_to(ROOT)})")
    with ThreadPoolExecutor(max_workers=16) as ex:
        results = list(ex.map(fetch_day, days))
    n = 0
    for d, js in zip(days, results):
        if not js:
            continue
        n += 1
        row = table.setdefault(d, {})
        for product, section in JSON_SECTIONS.items():
            for item in js.get(section, []):
                key = {"VOLUME": "", "OPEN INTEREST": "oi_"}.get(item["name"])
                if key is None:
                    continue
                row[f"{product}_{key}call"] = item["call"]
                row[f"{product}_{key}put"] = item["put"]
    print(f"  daily JSON: {n} trading days parsed")

    cols = [f"{p}_{k}" for p in PRODUCTS for k in ("call", "put")]
    cols += [f"{p}_oi_{k}" for p in PRODUCTS for k in ("call", "put")]
    with OUT.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", *cols])
        for d in sorted(table):
            w.writerow([d.isoformat(), *(table[d].get(c, "") for c in cols)])
    print(f"wrote {OUT.relative_to(ROOT)}: {len(table)} days {min(table)} -> {max(table)}")


if __name__ == "__main__":
    main()
