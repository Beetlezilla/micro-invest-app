from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.clock import month_start, utcnow
from .models import IntentState, InvestmentIntent, LedgerEntry, Order, OrderAllocation


def cash_balances(session: Session, user_id: str) -> dict[str, int]:
    rows = session.execute(
        select(LedgerEntry.account, func.sum(LedgerEntry.delta_pence))
        .where(LedgerEntry.user_id == user_id)
        .group_by(LedgerEntry.account)
    ).all()
    return {account: total or 0 for account, total in rows}


def positions(session: Session, user_id: str) -> list[dict]:
    """Holdings derived from filled order allocations."""
    rows = session.execute(
        select(
            OrderAllocation.ticker,
            func.sum(OrderAllocation.quantity_micro),
            func.sum(OrderAllocation.amount_pence),
        )
        .join(Order, Order.id == OrderAllocation.order_id)
        .where(OrderAllocation.user_id == user_id, Order.state == "filled")
        .group_by(OrderAllocation.ticker)
        .order_by(OrderAllocation.ticker)
    ).all()
    return [
        {"ticker": ticker, "quantity_micro": qty or 0, "cost_pence": cost or 0}
        for ticker, qty, cost in rows
    ]


def month_invested_pence(session: Session, user_id: str) -> int:
    """Sum of live intents this calendar month — feeds the monthly cap."""
    total = session.scalar(
        select(func.sum(InvestmentIntent.amount_pence)).where(
            InvestmentIntent.user_id == user_id,
            InvestmentIntent.state.in_(IntentState.ACTIVE),
            InvestmentIntent.created_at >= month_start(utcnow()),
        )
    )
    return total or 0
