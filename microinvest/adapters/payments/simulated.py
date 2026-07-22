from .base import PaymentProvider, PaymentResult


class SimulatedPayments(PaymentProvider):
    """Always-succeeding pull — stands in for a wallet balance or VRP mandate."""

    def __init__(self):
        self._counter = 0
        self.pulls: list[tuple[str, int]] = []

    def pull(self, user_ref: str, amount_pence: int) -> PaymentResult:
        self._counter += 1
        self.pulls.append((user_ref, amount_pence))
        return PaymentResult(ok=True, payment_ref=f"SIMPAY-{self._counter:06d}")
