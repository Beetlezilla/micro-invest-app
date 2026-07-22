"""Bank feed provider interface. The real implementation (Phase 1) is an Open
Banking AIS provider such as GoCardless Bank Account Data or TrueLayer."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class BankTransaction:
    provider_tx_id: str  # idempotency key — stable across re-fetches
    raw_descriptor: str
    amount_pence: int  # positive = money spent
    currency: str
    settled_at: datetime


class BankFeedProvider(ABC):
    provider_name = "unknown"  # matches BankLink.provider; ingest only fetches its own links

    @abstractmethod
    def fetch_settled_transactions(self, link_ref: str) -> list[BankTransaction]:
        """All settled transactions for a linked account. Callers dedupe on
        provider_tx_id, so returning already-seen transactions is fine."""
