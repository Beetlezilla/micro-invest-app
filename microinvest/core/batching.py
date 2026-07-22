"""Order batching: many small intents aggregate into one order per instrument,
then the fill is allocated back per intent. Quantities are integer micro-shares
(1 share = 1,000,000 micro-shares) so the books stay exact."""

from dataclasses import dataclass
from typing import Sequence

MICRO = 1_000_000


@dataclass(frozen=True)
class Allocation:
    intent_id: str
    amount_pence: int
    quantity_micro: int


def quantity_micro(amount_pence: int, price_pence: int) -> int:
    """Micro-shares bought for a notional amount, rounded half-up."""
    return (amount_pence * MICRO * 2 + price_pence) // (price_pence * 2)


def allocate(price_pence: int, intents: Sequence[tuple[str, int]]) -> list[Allocation]:
    """intents: (intent_id, amount_pence) pairs, all filled at one price."""
    return [
        Allocation(intent_id, amount, quantity_micro(amount, price_pence))
        for intent_id, amount in intents
    ]
