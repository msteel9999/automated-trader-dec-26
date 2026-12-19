"""Download per-symbol daily option volume from OCC (free, last ~2 years only).

For each symbol and trading day, sums call and put volume split by account type:
  C = customer, F = firm, M = market maker.
The customer-only put/call ratio is the cleaner sentiment measure (market makers
mostly take the other side and hedge).

Raw responses are cached per day in data/raw/occ/<SYMBOL>/<date>.csv, so reruns
only fetch new days. Because OCC only serves 2 years back, keep the cache: it is
the only way to build a longer symbol-level history.

Output: data/raw/occ_volume.csv  (date, symbol, cust_call, cust_put, all_call, all_put)
"""
from __future__ import annotations

import csv
import io
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "raw" / "occ"
OUT = ROOT / "data" / "raw" / "occ_volume.csv"
SYMBOLS = ["XLE", "XOP", "OIH", "USO"]
URL = ("https://marketdata.theocc.com/volume-query?reportDate={d}&format=csv&volumeQueryType=O"
       "&symbolType=U&symbol={s}&reportType=D&accountType=ALL&productKind=ALL&porc=BOTH")
NO_DATA = ("cannot be prior", "cannot be greater", "no data", "no records")


def fetch(sym: str, d: date) -> str | None:
    path = CACHE / sym / f"{d.isoformat()}.csv"
    if path.exists():
        return path.read_text()
    for attempt in range(3):
        try:
            req = urllib.request.Request(URL.format(d=d.strftime("%Y%m%d"), s=sym),
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                text = r.read().decode("utf-8", "replace")
            break
        except Exception:
            time.sleep(2 * (attempt + 1))
    else:
        return None
    if not text.startswith("quantity"):
        low = text.lower()
        # Holidays come back empty/with a message; cache them only once safely in the past.
        if any(m in low for m in NO_DATA) and "cannot be" in low:
            return None  # outside OCC's window: don't cache
        if d < date.today() - timedelta(days=7):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
        return ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return text


def summarize(text: str) -> dict[str, int]:
    out = {"cust_call": 0, "cust_put": 0, "all_call": 0, "all_put": 0}
    for r in csv.DictReader(io.StringIO(text)):
        try:
            q = int(r["quantity"])
        except (KeyError, ValueError):
            continue
        side = "call" if r["porc"] == "C" else "put"
        out[f"all_{side}"] += q
        if r["actype"] == "C":
            out[f"cust_{side}"] += q
    return out


def main() -> None:
    start = date.today() - timedelta(days=2 * 365 - 1)
    days = [start + timedelta(days=i) for i in range((date.today() - start).days)]
    days = [d for d in days if d.weekday() < 5]
    jobs = [(s, d) for s in SYMBOLS for d in days]
    with ThreadPoolExecutor(max_workers=8) as ex:
        texts = list(ex.map(lambda j: fetch(*j), jobs))

    # Also include anything cached from earlier runs that is now outside OCC's window.
    rows = {}
    for (s, d), t in zip(jobs, texts):
        if t:
            rows[(d, s)] = summarize(t)
    for f in CACHE.glob("*/*.csv"):
        key = (date.fromisoformat(f.stem), f.parent.name)
        if key not in rows and f.stat().st_size:
            rows[key] = summarize(f.read_text())

    with OUT.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "symbol", "cust_call", "cust_put", "all_call", "all_put"])
        for (d, s) in sorted(rows):
            r = rows[(d, s)]
            w.writerow([d.isoformat(), s, r["cust_call"], r["cust_put"], r["all_call"], r["all_put"]])
    for s in SYMBOLS:
        ds = sorted(d for d, sym in rows if sym == s)
        print(f"  {s}: {len(ds)} days {ds[0] if ds else '-'} -> {ds[-1] if ds else '-'}")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
