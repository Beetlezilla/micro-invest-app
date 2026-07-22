"""Funding sources: how proposed intents get cash reserved.

WalletFunding (Phase 1): draws on a pre-funded wallet balance. Intents the
wallet can't cover stay `proposed` and retry on the next cycle — nothing
fails, investing just waits for a top-up.

PullFunding (Phase 2 shape): one payment pull per user per sweep (VRP /
Direct Debit via a PaymentProvider). A failed pull fails the intents.
"""

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ..adapters.payments.base import PaymentProvider
from ..core.ledger import (
    CASH_AVAILABLE,
    Posting,
    funding_posting,
    topup_posting,
    wallet_funding_posting,
)
from ..db.models import FundingBatch, InvestmentIntent, LedgerEntry
from ..db.queries import cash_balances


def post_ledger(session: Session, user_id: str, posting: Posting, ref_type: str, ref_id: str):
    for account, delta in posting.lines:
        session.add(
            LedgerEntry(
                user_id=user_id,
                account=account,
                delta_pence=delta,
                ref_type=ref_type,
                ref_id=ref_id,
            )
        )


def topup(session: Session, user_id: str, amount_pence: int) -> int:
    """Add money to the user's wallet. Returns the new available balance."""
    post_ledger(session, user_id, topup_posting(amount_pence), "topup", uuid.uuid4().hex)
    session.flush()
    return cash_balances(session, user_id).get(CASH_AVAILABLE, 0)


@dataclass
class FundingResult:
    funded: list[InvestmentIntent] = field(default_factory=list)
    failed: list[InvestmentIntent] = field(default_factory=list)
    batch: FundingBatch | None = None
    deferred: int = 0  # intents left proposed for the next cycle


class FundingSource(ABC):
    @abstractmethod
    def fund_user(
        self, session: Session, user_id: str, intents: list[InvestmentIntent]
    ) -> FundingResult: ...


class WalletFunding(FundingSource):
    def fund_user(self, session, user_id, intents) -> FundingResult:
        available = cash_balances(session, user_id).get(CASH_AVAILABLE, 0)
        chosen: list[InvestmentIntent] = []
        total = 0
        for intent in intents:  # strict FIFO — no skipping ahead of older intents
            if total + intent.amount_pence > available:
                break
            chosen.append(intent)
            total += intent.amount_pence
        if not chosen:
            return FundingResult(deferred=len(intents))
        batch = FundingBatch(user_id=user_id, total_pence=total, payment_ref="wallet")
        session.add(batch)
        session.flush()
        post_ledger(session, user_id, wallet_funding_posting(total), "funding_batch", batch.id)
        return FundingResult(funded=chosen, batch=batch, deferred=len(intents) - len(chosen))


class PullFunding(FundingSource):
    def __init__(self, payments: PaymentProvider):
        self.payments = payments

    def fund_user(self, session, user_id, intents) -> FundingResult:
        total = sum(i.amount_pence for i in intents)
        result = self.payments.pull(user_id, total)
        if not result.ok:
            return FundingResult(failed=list(intents))
        batch = FundingBatch(user_id=user_id, total_pence=total, payment_ref=result.payment_ref)
        session.add(batch)
        session.flush()
        post_ledger(session, user_id, funding_posting(total), "funding_batch", batch.id)
        return FundingResult(funded=list(intents), batch=batch)
