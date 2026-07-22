"""Payment provider interface. The real implementation (Phase 2) is a VRP or
Direct Debit pull (e.g. TrueLayer VRP) funding the weekly sweep."""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class PaymentResult:
    ok: bool
    payment_ref: str
    failure_reason: str = ""


class PaymentProvider(ABC):
    @abstractmethod
    def pull(self, user_ref: str, amount_pence: int) -> PaymentResult: ...
