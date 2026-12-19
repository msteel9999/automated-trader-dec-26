"""Project-wide constants."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "data" / "processed" / "dataset.csv"
RESULTS = ROOT / "results"

# Chronological 70/30 split. Tune ONLY on the tuning period; the test period is
# run once, at the end, with --final-test.
TUNING_START = "2007-09-04"  # first day all default indicators (200-day MA, 120-day z) are warmed up
TUNING_END = "2020-11-30"
TEST_START = "2020-12-01"

STARTING_CASH = 100_000.0
COST_BPS = 5.0         # per side: spread + slippage on liquid ETFs (Alpaca charges no commission)
MIN_TRADE_WEIGHT = 0.05  # ignore rebalances smaller than 5% of equity

# Engine safety net (not part of any strategy): sell a position whose close is this
# far below its average entry price, and block re-entry until the strategy itself
# goes flat in that ticker. Guards against bad data / bugs in live trading.
EMERGENCY_STOP = 0.20
