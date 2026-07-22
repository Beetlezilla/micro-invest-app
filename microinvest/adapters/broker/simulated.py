from ...core.batching import quantity_micro
from ...core.clock import utcnow
from .base import BrokerProvider, Fill, UnknownInstrument

# Static GBP prices (pence per share). Phase 1 adds live prices + GBP/USD FX.
PRICE_TABLE_PENCE: dict[str, int] = {
    "AMZN": 17500,
    "TSCO.L": 385,
    "SBRY.L": 290,
    "SBUX": 7200,
    "NFLX": 95000,
    "GRG.L": 2200,
    "MCD": 23000,
    "UBER": 6800,
    "AAPL": 18500,
    "KO": 5500,
    "META": 55000,
    "ABF.L": 2200,
    "MDLZ": 5000,
    "DOM.L": 300,
    "PDD": 9200,
}


class SimulatedBroker(BrokerProvider):
    def __init__(self, prices: dict[str, int] | None = None):
        self._prices = dict(prices or PRICE_TABLE_PENCE)
        self._counter = 0

    def latest_price_pence(self, ticker: str) -> int:
        try:
            return self._prices[ticker]
        except KeyError:
            raise UnknownInstrument(ticker) from None

    def execute_notional_buy(self, ticker: str, amount_pence: int) -> Fill:
        price = self.latest_price_pence(ticker)
        self._counter += 1
        return Fill(
            broker_ref=f"SIMFILL-{self._counter:06d}",
            ticker=ticker,
            price_pence=price,
            quantity_micro=quantity_micro(amount_pence, price),
            executed_at=utcnow(),
        )
