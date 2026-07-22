import random
from datetime import datetime

from ...core.clock import utcnow
from .base import BankFeedProvider, BankTransaction

# (descriptor, (min_pence, max_pence)) — realistic UK card descriptors
SAMPLE_POOL: list[tuple[str, tuple[int, int]]] = [
    ("AMAZON.CO.UK*ORDER", (500, 15000)),
    ("TESCO STORES 2043", (800, 9000)),
    ("GREGGS 0871 LEEDS", (250, 700)),
    ("STARBUCKS LS1", (350, 600)),
    ("NETFLIX.COM", (1599, 1599)),
    ("THE LOCAL COFFEE CO", (250, 450)),
    ("UBER *TRIP", (600, 2500)),
    ("COSTA COFFEE 40112", (300, 550)),
    ("TEMU.COM LONDON", (1500, 6000)),
]


class SimulatedBankFeed(BankFeedProvider):
    """In-memory feed. Transactions are injected (or randomly generated) and
    persist across fetches, mirroring a real AIS provider re-returning history."""

    provider_name = "simulated"

    def __init__(self, seed: int | None = None):
        self._rng = random.Random(seed)
        self._transactions: dict[str, list[BankTransaction]] = {}
        self._counter = 0

    def inject(
        self,
        link_ref: str,
        descriptor: str,
        amount_pence: int,
        currency: str = "GBP",
        settled_at: datetime | None = None,
    ) -> BankTransaction:
        self._counter += 1
        tx = BankTransaction(
            provider_tx_id=f"sim-{self._counter:06d}",
            raw_descriptor=descriptor,
            amount_pence=amount_pence,
            currency=currency,
            settled_at=settled_at or utcnow(),
        )
        self._transactions.setdefault(link_ref, []).append(tx)
        return tx

    def generate_sample_day(self, link_ref: str, count: int = 5) -> list[BankTransaction]:
        out = []
        for _ in range(count):
            descriptor, (lo, hi) = self._rng.choice(SAMPLE_POOL)
            out.append(self.inject(link_ref, descriptor, self._rng.randint(lo, hi)))
        return out

    def fetch_settled_transactions(self, link_ref: str) -> list[BankTransaction]:
        return list(self._transactions.get(link_ref, []))
