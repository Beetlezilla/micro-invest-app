"""The background process: ingest -> evaluate -> fund -> execute.

Each stage is idempotent and independently runnable; run_cycle chains them.
The scheduler (workers/scheduler.py) puts these on intervals: ingest+evaluate
hourly, fund and execute daily by default.
"""

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..adapters.bank.base import BankFeedProvider
from ..adapters.broker.base import BrokerProvider
from ..core import rules as rules_engine
from ..core.batching import allocate
from ..core.ledger import investment_posting
from ..core.mapping import MappingSet, MerchantMatch, default_mapping_set
from ..core.money import fmt_pounds
from ..db.models import (
    BankLink,
    InstrumentMapping,
    IntentState,
    InvestmentIntent,
    MerchantOverrideRow,
    Order,
    OrderAllocation,
    Rules,
    Transaction,
)
from ..db.queries import month_invested_pence
from .funding import FundingSource, post_ledger


@dataclass
class CycleSummary:
    ingested: int = 0
    intents_created: int = 0
    intents_skipped: int = 0
    funding_batches: int = 0
    funded_pence: int = 0
    intents_deferred: int = 0
    orders: int = 0
    intents_filled: int = 0

    def to_dict(self) -> dict:
        return {
            "ingested": self.ingested,
            "intents_created": self.intents_created,
            "intents_skipped": self.intents_skipped,
            "funding_batches": self.funding_batches,
            "funded": fmt_pounds(self.funded_pence),
            "intents_deferred": self.intents_deferred,
            "orders": self.orders,
            "intents_filled": self.intents_filled,
        }


def mapping_set(session: Session) -> MappingSet:
    """Build the matcher from the DB table; fall back to the seed list."""
    rows = session.scalars(
        select(InstrumentMapping)
        .where(InstrumentMapping.enabled)
        .order_by(InstrumentMapping.created_at, InstrumentMapping.id)
    ).all()
    if not rows:
        return default_mapping_set()
    return MappingSet(
        (r.pattern, MerchantMatch(r.merchant_key, r.display_name, r.ticker, r.confidence))
        for r in rows
    )


def _load_ruleset(session: Session, user_id: str) -> rules_engine.RuleSet:
    row = session.get(Rules, user_id)
    if row is None:  # no rules row yet -> engine defaults
        return rules_engine.RuleSet()
    overrides = {
        o.merchant_key: rules_engine.MerchantOverride(
            enabled=o.enabled, invest_pct_bps=o.invest_pct_bps
        )
        for o in session.scalars(
            select(MerchantOverrideRow).where(MerchantOverrideRow.user_id == user_id)
        )
    }
    return rules_engine.RuleSet(
        invest_pct_bps=row.invest_pct_bps,
        min_behaviour=rules_engine.MinBehaviour(row.min_behaviour),
        monthly_cap_pence=row.monthly_cap_pence,
        paused=row.paused,
        merchant_overrides=overrides,
    )


def ingest(session: Session, bank: BankFeedProvider) -> int:
    """Pull settled transactions for every active link; dedupe on provider_tx_id."""
    ingested = 0
    mappings = mapping_set(session)
    links = session.scalars(
        select(BankLink).where(
            BankLink.status == "active",
            BankLink.provider == bank.provider_name,  # never ask a provider for another's links
        )
    )
    for link in links:
        txs = bank.fetch_settled_transactions(link.link_ref)
        if not txs:
            continue
        existing = set(
            session.scalars(
                select(Transaction.provider_tx_id).where(
                    Transaction.provider_tx_id.in_([t.provider_tx_id for t in txs])
                )
            )
        )
        for t in txs:
            if t.provider_tx_id in existing:
                continue
            match = mappings.map_descriptor(t.raw_descriptor)
            session.add(
                Transaction(
                    user_id=link.user_id,
                    bank_link_id=link.id,
                    provider_tx_id=t.provider_tx_id,
                    raw_descriptor=t.raw_descriptor,
                    amount_pence=t.amount_pence,
                    currency=t.currency,
                    settled_at=t.settled_at,
                    merchant_key=match.merchant_key if match else None,
                    merchant_display=match.display_name if match else None,
                    ticker=match.ticker if match else None,
                    mapping_confidence=match.confidence if match else None,
                )
            )
            ingested += 1
    session.flush()
    return ingested


def evaluate(session: Session) -> tuple[int, int]:
    """Run the rules engine over transactions that have no intent yet."""
    txs = session.scalars(
        select(Transaction)
        .outerjoin(InvestmentIntent, InvestmentIntent.transaction_id == Transaction.id)
        .where(InvestmentIntent.id.is_(None))
        .order_by(Transaction.settled_at, Transaction.id)
    ).all()
    created = skipped = 0
    ruleset_cache: dict[str, rules_engine.RuleSet] = {}
    for tx in txs:
        ruleset = ruleset_cache.get(tx.user_id)
        if ruleset is None:
            ruleset = _load_ruleset(session, tx.user_id)
            ruleset_cache[tx.user_id] = ruleset

        if tx.currency != "GBP":
            decision = rules_engine.Decision(
                rules_engine.Action.SKIP, reason="unsupported_currency"
            )
        else:
            decision = rules_engine.evaluate(
                amount_pence=tx.amount_pence,
                merchant_key=tx.merchant_key,
                mapping_confidence=tx.mapping_confidence,
                rules=ruleset,
                month_invested_pence=month_invested_pence(session, tx.user_id),
            )

        intent = InvestmentIntent(
            user_id=tx.user_id,
            transaction_id=tx.id,
            merchant_key=tx.merchant_key,
            ticker=tx.ticker,
        )
        if decision.action is rules_engine.Action.INVEST:
            intent.amount_pence = decision.amount_pence
            intent.state = IntentState.PROPOSED
            created += 1
        else:
            intent.state = IntentState.SKIPPED
            intent.skip_reason = decision.reason
            skipped += 1
        session.add(intent)
        session.flush()  # so the next tx's monthly-cap query sees this intent
    return created, skipped


def fund(session: Session, funding: FundingSource) -> tuple[int, int, int]:
    """Reserve cash for proposed intents via the configured funding source.

    Returns (batches, funded_pence, deferred)."""
    proposed = session.scalars(
        select(InvestmentIntent)
        .where(InvestmentIntent.state == IntentState.PROPOSED)
        .order_by(InvestmentIntent.created_at, InvestmentIntent.id)
    ).all()
    by_user: dict[str, list[InvestmentIntent]] = defaultdict(list)
    for intent in proposed:
        by_user[intent.user_id].append(intent)

    batches = total_funded = deferred = 0
    for user_id, intents in by_user.items():
        result = funding.fund_user(session, user_id, intents)
        for intent in result.funded:
            intent.state = IntentState.FUNDED
            intent.funding_batch_id = result.batch.id
            total_funded += intent.amount_pence
        for intent in result.failed:
            intent.state = IntentState.FAILED
            intent.skip_reason = "payment_failed"
        deferred += result.deferred
        if result.batch is not None:
            batches += 1
    session.flush()
    return batches, total_funded, deferred


def execute(session: Session, broker: BrokerProvider) -> tuple[int, int]:
    """Aggregate funded intents into one order per instrument, execute, allocate."""
    funded = session.scalars(
        select(InvestmentIntent)
        .where(InvestmentIntent.state == IntentState.FUNDED)
        .order_by(InvestmentIntent.created_at, InvestmentIntent.id)
    ).all()
    by_ticker: dict[str, list[InvestmentIntent]] = defaultdict(list)
    for intent in funded:
        by_ticker[intent.ticker].append(intent)

    orders = 0
    filled = 0
    for ticker, intents in by_ticker.items():
        total = sum(i.amount_pence for i in intents)
        fill = broker.execute_notional_buy(ticker, total)
        allocations = allocate(fill.price_pence, [(i.id, i.amount_pence) for i in intents])
        order = Order(
            ticker=ticker,
            total_amount_pence=total,
            broker_ref=fill.broker_ref,
            price_pence=fill.price_pence,
            quantity_micro=sum(a.quantity_micro for a in allocations),
            executed_at=fill.executed_at,
        )
        session.add(order)
        session.flush()

        alloc_by_intent = {a.intent_id: a for a in allocations}
        invested_by_user: dict[str, int] = defaultdict(int)
        for intent in intents:
            alloc = alloc_by_intent[intent.id]
            session.add(
                OrderAllocation(
                    order_id=order.id,
                    intent_id=intent.id,
                    user_id=intent.user_id,
                    ticker=ticker,
                    amount_pence=alloc.amount_pence,
                    quantity_micro=alloc.quantity_micro,
                )
            )
            intent.state = IntentState.FILLED
            intent.order_id = order.id
            invested_by_user[intent.user_id] += intent.amount_pence
            filled += 1
        for user_id, amount in invested_by_user.items():
            post_ledger(session, user_id, investment_posting(amount), "order", order.id)
        orders += 1
    session.flush()
    return orders, filled


def run_cycle(
    session: Session,
    bank: BankFeedProvider,
    funding: FundingSource,
    broker: BrokerProvider,
) -> CycleSummary:
    summary = CycleSummary()
    summary.ingested = ingest(session, bank)
    summary.intents_created, summary.intents_skipped = evaluate(session)
    summary.funding_batches, summary.funded_pence, summary.intents_deferred = fund(
        session, funding
    )
    summary.orders, summary.intents_filled = execute(session, broker)
    session.commit()
    return summary
