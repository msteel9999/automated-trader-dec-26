"""Minimal Alpaca REST client (paper trading only).

Keys come from environment variables or the git-ignored .env file:
  APCA_API_KEY_ID, APCA_API_SECRET_KEY, APCA_API_BASE_URL
Refuses to talk to anything but the paper endpoint.
"""
from __future__ import annotations

import os

import requests

from .config import ROOT

PAPER_URL = "https://paper-api.alpaca.markets/v2"


def load_env(path=ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip() and not os.environ.get(k.strip()):
                os.environ[k.strip()] = v.strip()


class AlpacaError(RuntimeError):
    pass


class Alpaca:
    def __init__(self):
        load_env()
        self.base = os.environ.get("APCA_API_BASE_URL", PAPER_URL).rstrip("/")
        if "paper-api" not in self.base:
            raise AlpacaError(f"refusing non-paper endpoint {self.base}")
        key, secret = os.environ.get("APCA_API_KEY_ID"), os.environ.get("APCA_API_SECRET_KEY")
        if not key or not secret:
            raise AlpacaError(f"Alpaca keys missing: fill in APCA_API_KEY_ID and APCA_API_SECRET_KEY in {ROOT / '.env'}")
        self.s = requests.Session()
        self.s.headers.update({"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})

    def _req(self, method: str, path: str, **kw):
        r = self.s.request(method, f"{self.base}{path}", timeout=30, **kw)
        if r.status_code in (401, 403):
            raise AlpacaError(f"Alpaca rejected the keys (HTTP {r.status_code}): they may be expired "
                              "or regenerated. Create new paper keys and update .env.")
        if r.status_code >= 400:
            raise AlpacaError(f"{method} {path} -> HTTP {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else None

    def account(self) -> dict:
        return self._req("GET", "/account")

    def clock(self) -> dict:
        return self._req("GET", "/clock")

    def positions(self) -> list[dict]:
        return self._req("GET", "/positions")

    def open_orders(self) -> list[dict]:
        return self._req("GET", "/orders", params={"status": "open", "limit": 500})

    def cancel(self, order_id: str) -> None:
        self._req("DELETE", f"/orders/{order_id}")

    def market_order(self, symbol: str, qty: float, side: str) -> dict:
        """Market DAY order (fractional qty allowed). Sent before the open, it is queued for the open."""
        return self._req("POST", "/orders", json={
            "symbol": symbol, "qty": str(qty), "side": side,
            "type": "market", "time_in_force": "day",
        })
