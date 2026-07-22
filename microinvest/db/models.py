import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.clock import utcnow
from .database import Base


def _id() -> str:
    return uuid.uuid4().hex


class IntentState:
    PROPOSED = "proposed"  # rules engine said invest; awaiting funding
    FUNDED = "funded"  # cash pulled and reserved
    FILLED = "filled"  # order executed, position allocated
    SKIPPED = "skipped"  # rules engine said no (reason recorded)
    FAILED = "failed"  # funding failed

    ACTIVE = (PROPOSED, FUNDED, FILLED)  # states that count toward monthly cap


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(200), default=None)
    totp_secret: Mapped[str | None] = mapped_column(String(64), default=None)
    push_token: Mapped[str | None] = mapped_column(String(64), unique=True, default=None)
    is_admin: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class InviteCode(Base):
    __tablename__ = "invite_codes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    used_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), default=None)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AdminAuditLog(Base):
    """Every admin access to another user's data is recorded here."""

    __tablename__ = "admin_audit_log"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    admin_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40))
    target_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BankLink(Base):
    __tablename__ = "bank_links"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    provider: Mapped[str] = mapped_column(String(40))
    link_ref: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Rules(Base):
    __tablename__ = "rules"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    invest_pct_bps: Mapped[int] = mapped_column(default=1000)  # 1000 = 10%
    min_behaviour: Mapped[str] = mapped_column(String(20), default="round_up")
    monthly_cap_pence: Mapped[int | None] = mapped_column(default=None)
    paused: Mapped[bool] = mapped_column(default=False)


class MerchantOverrideRow(Base):
    __tablename__ = "merchant_overrides"
    __table_args__ = (UniqueConstraint("user_id", "merchant_key"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    merchant_key: Mapped[str] = mapped_column(String(60))
    enabled: Mapped[bool] = mapped_column(default=True)
    invest_pct_bps: Mapped[int | None] = mapped_column(default=None)


class InstrumentMapping(Base):
    __tablename__ = "instrument_mappings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    pattern: Mapped[str] = mapped_column(String(200), unique=True)  # regex, first match wins
    merchant_key: Mapped[str] = mapped_column(String(60))
    display_name: Mapped[str] = mapped_column(String(120))
    ticker: Mapped[str] = mapped_column(String(12))
    confidence: Mapped[float]
    enabled: Mapped[bool] = mapped_column(default=True)
    source: Mapped[str] = mapped_column(String(20), default="seed")  # seed | user
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    bank_link_id: Mapped[str] = mapped_column(ForeignKey("bank_links.id"))
    provider_tx_id: Mapped[str] = mapped_column(String(80), unique=True)
    raw_descriptor: Mapped[str] = mapped_column(String(200))
    amount_pence: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3))
    settled_at: Mapped[datetime] = mapped_column(DateTime)
    # Mapping snapshot at ingest time, for auditability
    merchant_key: Mapped[str | None] = mapped_column(String(60), default=None)
    merchant_display: Mapped[str | None] = mapped_column(String(120), default=None)
    ticker: Mapped[str | None] = mapped_column(String(12), default=None)
    mapping_confidence: Mapped[float | None] = mapped_column(default=None)
    ingested_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class InvestmentIntent(Base):
    __tablename__ = "investment_intents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"), unique=True)
    merchant_key: Mapped[str | None] = mapped_column(String(60), default=None)
    ticker: Mapped[str | None] = mapped_column(String(12), default=None)
    amount_pence: Mapped[int] = mapped_column(default=0)
    state: Mapped[str] = mapped_column(String(20))
    skip_reason: Mapped[str | None] = mapped_column(String(60), default=None)
    funding_batch_id: Mapped[str | None] = mapped_column(
        ForeignKey("funding_batches.id"), default=None
    )
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class FundingBatch(Base):
    __tablename__ = "funding_batches"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    total_pence: Mapped[int]
    payment_ref: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(20), default="settled")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    ticker: Mapped[str] = mapped_column(String(12))
    total_amount_pence: Mapped[int]
    state: Mapped[str] = mapped_column(String(20), default="filled")
    broker_ref: Mapped[str | None] = mapped_column(String(80), default=None)
    price_pence: Mapped[int | None] = mapped_column(default=None)
    quantity_micro: Mapped[int | None] = mapped_column(default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class OrderAllocation(Base):
    __tablename__ = "order_allocations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"))
    intent_id: Mapped[str] = mapped_column(ForeignKey("investment_intents.id"), unique=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    ticker: Mapped[str] = mapped_column(String(12))
    amount_pence: Mapped[int]
    quantity_micro: Mapped[int]


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    account: Mapped[str] = mapped_column(String(30))
    delta_pence: Mapped[int]
    ref_type: Mapped[str] = mapped_column(String(30))
    ref_id: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
