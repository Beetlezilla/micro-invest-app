"""Live-priced broker: real market prices, still no real money.

Fills and valuations use Yahoo Finance's public chart endpoint (TradingView
has no public price API; Yahoo needs no key and covers both US tickers and
London .L tickers). Orders remain simulated — nothing is ever bought.

Currency handling: LSE quotes arrive in pence ("GBp"), US quotes in USD and
are converted with the live GBPUSD=X rate. Prices cache for TTL seconds; on
any fetch failure we serve the last known price, then the static fallback
table, so the app keeps working offline.
"""

import time

import httpx

from ...core.batching import quantity_micro
from ...core.clock import utcnow
from .base import BrokerProvider, Fill, UnknownInstrument
from .simulated import PRICE_TABLE_PENCE

YAHOO_BASE = "https://query1.finance.yahoo.com"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
DEFAULT_TTL_SECONDS = 300.0


class LivePricedBroker(BrokerProvider):
    def __init__(
        self,
        base_url: str = YAHOO_BASE,
        transport: httpx.BaseTransport | None = None,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        fallback_prices: dict[str, int] | None = None,
    ):
        self._http = httpx.Client(
            base_url=base_url, headers=HEADERS, timeout=10.0, transport=transport
        )
        self._ttl = ttl_seconds
        self._prices: dict[str, tuple[int, float]] = {}  # ticker -> (pence, fetched_at)
        self._fx: tuple[float, float] | None = None  # (usd_per_gbp, fetched_at)
        self._fallback = dict(fallback_prices or PRICE_TABLE_PENCE)
        self._counter = 0

    def _quote(self, symbol: str) -> tuple[float, str]:
        response = self._http.get(
            f"/v8/finance/chart/{symbol}", params={"range": "1d", "interval": "1d"}
        )
        response.raise_for_status()
        meta = response.json()["chart"]["result"][0]["meta"]
        return float(meta["regularMarketPrice"]), meta.get("currency", "")

    def _usd_per_gbp(self) -> float:
        now = time.time()
        if self._fx is not None and now - self._fx[1] < self._ttl:
            return self._fx[0]
        rate, _ = self._quote("GBPUSD=X")
        self._fx = (rate, now)
        return rate

    def latest_price_pence(self, ticker: str) -> int:
        now = time.time()
        cached = self._prices.get(ticker)
        if cached is not None and now - cached[1] < self._ttl:
            return cached[0]
        try:
            price, currency = self._quote(ticker)
            if currency == "GBp":  # LSE quotes are already pence
                pence = int(round(price))
            elif currency == "GBP":
                pence = int(round(price * 100))
            elif currency == "USD":
                pence = int(round(price / self._usd_per_gbp() * 100))
            else:
                raise ValueError(f"unhandled quote currency {currency!r} for {ticker}")
            self._prices[ticker] = (pence, now)
            return pence
        except Exception:
            if cached is not None:
                return cached[0]  # stale beats dead
            if ticker in self._fallback:
                return self._fallback[ticker]
            raise UnknownInstrument(ticker) from None

    def execute_notional_buy(self, ticker: str, amount_pence: int) -> Fill:
        price = self.latest_price_pence(ticker)
        self._counter += 1
        return Fill(
            broker_ref=f"LIVE-{self._counter:06d}",
            ticker=ticker,
            price_pence=price,
            quantity_micro=quantity_micro(amount_pence, price),
            executed_at=utcnow(),
        )
