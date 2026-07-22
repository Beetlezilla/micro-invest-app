"""Double-entry ledger primitives.

Accounts (per user):
  external        — the outside world (user's bank account)
  cash:available  — the wallet: topped-up money not yet earmarked
  cash:reserved   — money earmarked for pending orders
  invested        — cost basis of executed investments

Every posting sums to zero, so external == -(available + reserved + invested)
always holds.
"""

from dataclasses import dataclass
from typing import Iterable

EXTERNAL = "external"
CASH_AVAILABLE = "cash:available"
CASH_RESERVED = "cash:reserved"
INVESTED = "invested"


@dataclass(frozen=True)
class Posting:
    lines: tuple[tuple[str, int], ...]  # (account, delta_pence)

    def __post_init__(self):
        if sum(delta for _, delta in self.lines) != 0:
            raise ValueError(f"unbalanced posting: {self.lines}")


def funding_posting(amount_pence: int) -> Posting:
    """User's bank -> reserved cash (Phase 2 pull mode: VRP / Direct Debit)."""
    if amount_pence <= 0:
        raise ValueError("funding amount must be positive")
    return Posting(((EXTERNAL, -amount_pence), (CASH_RESERVED, amount_pence)))


def topup_posting(amount_pence: int) -> Posting:
    """User's bank -> wallet (Phase 1 wallet mode)."""
    if amount_pence <= 0:
        raise ValueError("top-up amount must be positive")
    return Posting(((EXTERNAL, -amount_pence), (CASH_AVAILABLE, amount_pence)))


def wallet_funding_posting(amount_pence: int) -> Posting:
    """Wallet -> reserved cash, when intents are funded from the wallet."""
    if amount_pence <= 0:
        raise ValueError("funding amount must be positive")
    return Posting(((CASH_AVAILABLE, -amount_pence), (CASH_RESERVED, amount_pence)))


def investment_posting(amount_pence: int) -> Posting:
    """Reserved cash -> invested, when an order fills."""
    if amount_pence <= 0:
        raise ValueError("investment amount must be positive")
    return Posting(((CASH_RESERVED, -amount_pence), (INVESTED, amount_pence)))


def balance(lines: Iterable[tuple[str, int]], account: str) -> int:
    return sum(delta for acct, delta in lines if acct == account)
