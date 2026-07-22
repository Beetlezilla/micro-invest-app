"""Micro Invest API (Phase 1).

Single demo user, no auth yet. Run with:
    uvicorn "microinvest.api.main:create_app" --factory --reload

Providers come from the environment (see microinvest/config.py).

Real purchases arrive two ways:
  - POST /ingest/push — pushed instantly from an iOS Wallet automation
    (token-protected; the only ingest path that works for UK banks while
    Open Banking AIS access remains gated for solo developers)
  - a BankFeedProvider poll (Enable Banking for EEA; GoCardless grandfathered)
"""

import hmac
import re
import secrets as pysecrets
import uuid

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import __version__
from ..adapters.bank.enablebanking import EnableBankingFeed
from ..adapters.bank.gocardless import GoCardlessBankFeed
from ..adapters.bank.plaid import PlaidBankFeed
from ..adapters.bank.simulated import SimulatedBankFeed
from ..config import Settings, build_bank, build_broker, build_funding, db_encryption_key
from ..core.batching import MICRO
from ..core.clock import utcnow
from ..core.ledger import CASH_AVAILABLE, CASH_RESERVED, INVESTED
from ..core.money import fmt_pounds, to_pence, to_pence_lenient
from ..db.database import init_db, make_engine, make_session_factory
from ..db.models import (
    AdminAuditLog,
    BankLink,
    InstrumentMapping,
    InviteCode,
    InvestmentIntent,
    MerchantOverrideRow,
    Rules,
    Transaction,
    User,
)
from ..db.queries import cash_balances, month_invested_pence, positions
from ..db.seed import seed_demo, seed_mappings
from ..workers.funding import topup
from ..workers.pipeline import evaluate, execute, fund, mapping_set, run_cycle
from .schemas import (
    EnableBankingLinkStart,
    PlaidSandboxLink,
    PushPurchase,
    GoCardlessLinkComplete,
    GoCardlessLinkStart,
    MappingCreate,
    MappingUpdate,
    MerchantOverrideUpdate,
    RulesUpdate,
    SimulatedPurchase,
    WalletTopup,
    bps_to_pct,
    pct_to_bps,
)

router = APIRouter()


def get_session(request: Request):
    session: Session = request.app.state.session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _fmt_or_none(pence: int | None) -> str | None:
    return None if pence is None else fmt_pounds(pence)


def current_user(request: Request, session: Session) -> User:
    """The authenticated user; falls back to the owner when auth is disabled."""
    user_id = getattr(request.state, "user_id", None)
    if user_id:
        user = session.get(User, user_id)
        if user is not None:
            return user
    if not request.app.state.settings.auth_enabled:
        return seed_demo(session)
    raise HTTPException(status_code=401, detail="authentication required")


def require_admin(user: User) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="admin only")
    return user


def _audit(session: Session, admin: User, action: str, target_user_id: str | None):
    session.add(AdminAuditLog(admin_id=admin.id, action=action, target_user_id=target_user_id))
    session.flush()


@router.get("/")
def root():
    return {"service": "Micro Invest", "version": __version__, "docs": "/docs"}


# --- rules -----------------------------------------------------------------


@router.get("/me")
def me(request: Request, session: Session = Depends(get_session)):
    user = current_user(request, session)
    return {"name": user.name, "email": user.email, "is_admin": user.is_admin}


@router.get("/rules")
def get_rules(request: Request, session: Session = Depends(get_session)):
    user = current_user(request, session)
    rules = session.get(Rules, user.id)
    overrides = session.scalars(
        select(MerchantOverrideRow).where(MerchantOverrideRow.user_id == user.id)
    ).all()
    return {
        "invest_pct": bps_to_pct(rules.invest_pct_bps),
        "min_behaviour": rules.min_behaviour,
        "monthly_cap": _fmt_or_none(rules.monthly_cap_pence),
        "paused": rules.paused,
        "month_invested": fmt_pounds(month_invested_pence(session, user.id)),
        "merchant_overrides": {
            o.merchant_key: {
                "enabled": o.enabled,
                "invest_pct": bps_to_pct(o.invest_pct_bps) if o.invest_pct_bps else None,
            }
            for o in overrides
        },
    }


@router.put("/rules")
def update_rules(body: RulesUpdate, request: Request, session: Session = Depends(get_session)):
    user = current_user(request, session)
    rules = session.get(Rules, user.id)
    data = body.model_dump(exclude_unset=True)
    if data.get("invest_pct") is not None:
        rules.invest_pct_bps = pct_to_bps(body.invest_pct)
    if data.get("min_behaviour") is not None:
        rules.min_behaviour = body.min_behaviour
    if body.clear_monthly_cap:
        rules.monthly_cap_pence = None
    elif data.get("monthly_cap") is not None:
        rules.monthly_cap_pence = to_pence(body.monthly_cap)
    session.flush()
    return {"ok": True, "invest_pct": bps_to_pct(rules.invest_pct_bps)}


@router.post("/rules/pause")
def pause(request: Request, session: Session = Depends(get_session)):
    user = current_user(request, session)
    session.get(Rules, user.id).paused = True
    return {"ok": True, "paused": True}


@router.post("/rules/resume")
def resume(request: Request, session: Session = Depends(get_session)):
    user = current_user(request, session)
    session.get(Rules, user.id).paused = False
    return {"ok": True, "paused": False}


@router.put("/rules/merchants/{merchant_key}")
def update_merchant_override(
    merchant_key: str,
    body: MerchantOverrideUpdate,
    request: Request,
    session: Session = Depends(get_session),
):
    user = current_user(request, session)
    row = session.scalar(
        select(MerchantOverrideRow).where(
            MerchantOverrideRow.user_id == user.id,
            MerchantOverrideRow.merchant_key == merchant_key,
        )
    )
    if row is None:
        row = MerchantOverrideRow(user_id=user.id, merchant_key=merchant_key)
        session.add(row)
    row.enabled = body.enabled
    row.invest_pct_bps = pct_to_bps(body.invest_pct) if body.invest_pct is not None else None
    session.flush()
    return {"ok": True, "merchant_key": merchant_key, "enabled": row.enabled}


# --- wallet ----------------------------------------------------------------


@router.get("/wallet")
def get_wallet(request: Request, session: Session = Depends(get_session)):
    user = current_user(request, session)
    balances = cash_balances(session, user.id)
    return {
        "available": fmt_pounds(balances.get(CASH_AVAILABLE, 0)),
        "reserved": fmt_pounds(balances.get(CASH_RESERVED, 0)),
        "invested": fmt_pounds(balances.get(INVESTED, 0)),
    }


@router.post("/wallet/topup")
def wallet_topup(body: WalletTopup, request: Request, session: Session = Depends(get_session)):
    user = current_user(request, session)
    balance = topup(session, user.id, to_pence(body.amount))
    return {"ok": True, "available": fmt_pounds(balance)}


# --- merchant mappings -------------------------------------------------------


@router.get("/mappings")
def list_mappings(session: Session = Depends(get_session)):
    rows = session.scalars(
        select(InstrumentMapping).order_by(InstrumentMapping.created_at, InstrumentMapping.id)
    ).all()
    return [
        {
            "id": r.id,
            "pattern": r.pattern,
            "merchant_key": r.merchant_key,
            "display_name": r.display_name,
            "ticker": r.ticker,
            "confidence": r.confidence,
            "enabled": r.enabled,
            "source": r.source,
        }
        for r in rows
    ]


@router.post("/mappings")
def create_mapping(body: MappingCreate, request: Request, session: Session = Depends(get_session)):
    require_admin(current_user(request, session))  # shared table -> admin only
    try:
        re.compile(body.pattern)
    except re.error as exc:
        raise HTTPException(status_code=422, detail=f"invalid regex pattern: {exc}")
    merchant_key = body.merchant_key or re.sub(r"[^a-z0-9]+", "_", body.display_name.lower()).strip("_")
    row = InstrumentMapping(
        pattern=body.pattern,
        merchant_key=merchant_key,
        display_name=body.display_name,
        ticker=body.ticker,
        confidence=body.confidence,
        source="user",
    )
    session.add(row)
    session.flush()
    return {"ok": True, "id": row.id, "merchant_key": merchant_key}


@router.put("/mappings/{mapping_id}")
def update_mapping(
    mapping_id: str, body: MappingUpdate, request: Request, session: Session = Depends(get_session)
):
    require_admin(current_user(request, session))  # shared table -> admin only
    row = session.get(InstrumentMapping, mapping_id)
    if row is None:
        raise HTTPException(status_code=404, detail="mapping not found")
    row.enabled = body.enabled
    session.flush()
    return {"ok": True, "id": row.id, "enabled": row.enabled}


# --- admin: invite codes ---------------------------------------------------------


@router.get("/admin/invites")
def list_invites(request: Request, session: Session = Depends(get_session)):
    require_admin(current_user(request, session))
    rows = session.scalars(
        select(InviteCode).order_by(InviteCode.created_at.desc())
    ).all()
    return [
        {
            "code": r.code,
            "used": r.used_by is not None,
            "used_at": r.used_at.isoformat() if r.used_at else None,
        }
        for r in rows
    ]


@router.post("/admin/invites")
def create_invite(request: Request, session: Session = Depends(get_session)):
    user = require_admin(current_user(request, session))
    code = f"MI-{pysecrets.token_hex(3).upper()}"
    session.add(InviteCode(code=code, created_by=user.id))
    session.flush()
    return {"ok": True, "code": code}


# --- bank links (Enable Banking) ----------------------------------------------


@router.get("/links/enablebanking/banks")
def list_enablebanking_banks(request: Request, country: str = "GB"):
    bank = request.app.state.bank
    if not isinstance(bank, EnableBankingFeed):
        raise HTTPException(
            status_code=400,
            detail="bank provider is not enablebanking - set MICROINVEST_BANK=enablebanking "
            "with ENABLEBANKING_APP_ID/ENABLEBANKING_KEY_PATH",
        )
    return bank.list_banks(country=country)


@router.post("/links/enablebanking")
def start_enablebanking_link(
    body: EnableBankingLinkStart, request: Request, session: Session = Depends(get_session)
):
    bank = request.app.state.bank
    if not isinstance(bank, EnableBankingFeed):
        raise HTTPException(
            status_code=400,
            detail="bank provider is not enablebanking - set MICROINVEST_BANK=enablebanking "
            "with ENABLEBANKING_APP_ID/ENABLEBANKING_KEY_PATH",
        )
    require_admin(current_user(request, session))  # bank linking is an operator action
    settings: Settings = request.app.state.settings
    result = bank.start_auth(
        redirect_url=settings.link_redirect_url,
        bank_name=body.bank_name,
        country=body.country,
    )
    return {
        "ok": True,
        **result,
        "hint": "open `url` and authorise your bank - the redirect completes the link automatically",
    }


@router.get("/links/callback")
def links_callback(
    request: Request,
    session: Session = Depends(get_session),
    code: str | None = None,
    error: str | None = None,
):
    """Where the bank sends the user back after authorising (Enable Banking)."""
    if error:
        return {"ok": False, "error": error, "hint": "authorisation failed or was cancelled"}
    bank = request.app.state.bank
    if not isinstance(bank, EnableBankingFeed):
        raise HTTPException(status_code=400, detail="bank provider is not enablebanking")
    if not code:
        raise HTTPException(status_code=400, detail="missing ?code= from the bank redirect")
    result = bank.create_session(code)
    user = seed_demo(session)
    existing = session.scalar(
        select(BankLink).where(BankLink.link_ref == result["session_id"])
    )
    if existing is None:
        session.add(
            BankLink(user_id=user.id, provider="enablebanking", link_ref=result["session_id"])
        )
        session.flush()
    return {
        "ok": True,
        "link_ref": result["session_id"],
        "linked_accounts": len(result["account_uids"]),
        "message": "Bank linked - transactions will flow in on the next cycle",
    }


# --- bank links (Plaid) ---------------------------------------------------------


@router.post("/links/plaid/sandbox")
def create_plaid_sandbox_link(
    body: PlaidSandboxLink, request: Request, session: Session = Depends(get_session)
):
    """Sandbox-only: link one of Plaid's fake banks without the Link UI."""
    bank = request.app.state.bank
    if not isinstance(bank, PlaidBankFeed):
        raise HTTPException(
            status_code=400,
            detail="bank provider is not plaid - set MICROINVEST_BANK=plaid with "
            "PLAID_CLIENT_ID/PLAID_SECRET",
        )
    if bank.environment != "sandbox":
        raise HTTPException(status_code=400, detail="sandbox links only work in sandbox env")
    user = require_admin(current_user(request, session))
    access_token = bank.create_sandbox_access_token(body.institution_id)
    existing = session.scalar(select(BankLink).where(BankLink.link_ref == access_token))
    if existing is None:
        session.add(BankLink(user_id=user.id, provider="plaid", link_ref=access_token))
        session.flush()
    return {"ok": True, "message": "sandbox bank linked - POST /run-cycle to ingest"}


# --- bank links (GoCardless — closed to new signups since 2025) -----------------


@router.post("/links/gocardless")
def start_gocardless_link(
    body: GoCardlessLinkStart, request: Request, session: Session = Depends(get_session)
):
    bank = request.app.state.bank
    if not isinstance(bank, GoCardlessBankFeed):
        raise HTTPException(
            status_code=400,
            detail="bank provider is not gocardless - set MICROINVEST_BANK=gocardless "
            "with GOCARDLESS_SECRET_ID/GOCARDLESS_SECRET_KEY",
        )
    user = require_admin(current_user(request, session))
    settings: Settings = request.app.state.settings
    result = bank.create_requisition(
        redirect_url=settings.gocardless_redirect_url,
        institution_id=body.institution_id,
        reference=user.id,
    )
    return {
        "ok": True,
        **result,
        "hint": "open `link` and authorise, then POST /links/gocardless/complete",
    }


@router.post("/links/gocardless/complete")
def complete_gocardless_link(
    body: GoCardlessLinkComplete, request: Request, session: Session = Depends(get_session)
):
    user = require_admin(current_user(request, session))
    existing = session.scalar(
        select(BankLink).where(BankLink.link_ref == body.requisition_id)
    )
    if existing is None:
        session.add(
            BankLink(user_id=user.id, provider="gocardless", link_ref=body.requisition_id)
        )
        session.flush()
    return {"ok": True, "link_ref": body.requisition_id}


# --- data ---------------------------------------------------------------------


def _transactions_payload(session: Session, user: User) -> list[dict]:
    rows = session.execute(
        select(Transaction, InvestmentIntent)
        .outerjoin(InvestmentIntent, InvestmentIntent.transaction_id == Transaction.id)
        .where(Transaction.user_id == user.id)
        .order_by(Transaction.settled_at.desc(), Transaction.id.desc())
    ).all()
    return [
        {
            "descriptor": tx.raw_descriptor,
            "amount": fmt_pounds(tx.amount_pence),
            "currency": tx.currency,
            "settled_at": tx.settled_at.isoformat(),
            "merchant": tx.merchant_display,
            "ticker": tx.ticker,
            "intent": None
            if intent is None
            else {
                "state": intent.state,
                "amount": fmt_pounds(intent.amount_pence),
                "reason": intent.skip_reason,
            },
        }
        for tx, intent in rows
    ]


@router.get("/transactions")
def list_transactions(request: Request, session: Session = Depends(get_session)):
    return _transactions_payload(session, current_user(request, session))


@router.get("/intents")
def list_intents(request: Request, session: Session = Depends(get_session)):
    user = current_user(request, session)
    intents = session.scalars(
        select(InvestmentIntent)
        .where(InvestmentIntent.user_id == user.id)
        .order_by(InvestmentIntent.created_at.desc(), InvestmentIntent.id.desc())
    ).all()
    return [
        {
            "id": i.id,
            "ticker": i.ticker,
            "amount": fmt_pounds(i.amount_pence),
            "state": i.state,
            "reason": i.skip_reason,
        }
        for i in intents
    ]


def _portfolio_payload(broker, session: Session, user: User) -> dict:
    mappings = mapping_set(session)
    balances = cash_balances(session, user.id)
    holdings = []
    total_value = 0
    for pos in positions(session, user.id):
        price = broker.latest_price_pence(pos["ticker"])
        value = pos["quantity_micro"] * price // MICRO
        total_value += value
        holdings.append(
            {
                "ticker": pos["ticker"],
                "name": mappings.display_for_ticker(pos["ticker"]),
                "quantity": f"{pos['quantity_micro'] / MICRO:.6f}",
                "cost": fmt_pounds(pos["cost_pence"]),
                "value": fmt_pounds(value),
                "gain": fmt_pounds(value - pos["cost_pence"]),
            }
        )
    available = balances.get(CASH_AVAILABLE, 0)
    reserved = balances.get(CASH_RESERVED, 0)
    return {
        "currency": "GBP",
        "cash_available": fmt_pounds(available),
        "cash_reserved": fmt_pounds(reserved),
        "invested_cost": fmt_pounds(balances.get(INVESTED, 0)),
        "positions": holdings,
        "total_value": fmt_pounds(total_value + available + reserved),
    }


@router.get("/portfolio")
def portfolio(request: Request, session: Session = Depends(get_session)):
    return _portfolio_payload(
        request.app.state.broker, session, current_user(request, session)
    )


# --- admin: full visibility (every access is audit-logged) -----------------------


@router.get("/admin/users")
def admin_users(request: Request, session: Session = Depends(get_session)):
    require_admin(current_user(request, session))
    out = []
    for u in session.scalars(select(User).order_by(User.created_at)):
        balances = cash_balances(session, u.id)
        tx_count = session.scalar(
            select(func.count()).select_from(Transaction).where(Transaction.user_id == u.id)
        )
        last = session.scalar(
            select(func.max(Transaction.settled_at)).where(Transaction.user_id == u.id)
        )
        out.append(
            {
                "id": u.id,
                "name": u.name,
                "email": u.email,
                "is_admin": u.is_admin,
                "invested": fmt_pounds(balances.get(INVESTED, 0)),
                "transactions": tx_count,
                "last_active": last.isoformat() if last else None,
            }
        )
    return out


@router.get("/admin/users/{user_id}/portfolio")
def admin_view_portfolio(user_id: str, request: Request, session: Session = Depends(get_session)):
    admin = require_admin(current_user(request, session))
    target = session.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="no such user")
    _audit(session, admin, "view_portfolio", target.id)
    return _portfolio_payload(request.app.state.broker, session, target)


@router.get("/admin/users/{user_id}/transactions")
def admin_view_transactions(
    user_id: str, request: Request, session: Session = Depends(get_session)
):
    admin = require_admin(current_user(request, session))
    target = session.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="no such user")
    _audit(session, admin, "view_transactions", target.id)
    return _transactions_payload(session, target)


@router.get("/admin/audit")
def admin_audit_log(request: Request, session: Session = Depends(get_session)):
    require_admin(current_user(request, session))
    names = {u.id: u.name for u in session.scalars(select(User))}
    rows = session.scalars(
        select(AdminAuditLog).order_by(AdminAuditLog.created_at.desc()).limit(100)
    ).all()
    return [
        {
            "admin": names.get(r.admin_id, r.admin_id),
            "action": r.action,
            "target": names.get(r.target_user_id, r.target_user_id),
            "at": r.created_at.isoformat(),
        }
        for r in rows
    ]


# --- push ingestion (iOS Wallet automation) --------------------------------------


def _user_for_push_token(session: Session, settings: Settings, token: str) -> User | None:
    """Identify whose purchase this is. The owner's legacy global token and
    per-user tokens both work; comparisons are constant-time."""
    if settings.push_token and hmac.compare_digest(token, settings.push_token):
        return seed_demo(session)
    for candidate in session.scalars(select(User).where(User.push_token.is_not(None))):
        if hmac.compare_digest(token, candidate.push_token):
            return candidate
    return None


@router.post("/ingest/push")
def push_purchase(
    body: PushPurchase,
    request: Request,
    session: Session = Depends(get_session),
    x_push_token: str | None = Header(None),
):
    """A real-world purchase pushed from the phone the moment a card is used.
    Ingests it and runs the full pipeline immediately, so the response can say
    what was invested — the phone shows it as a notification."""
    settings: Settings = request.app.state.settings
    any_user_tokens = session.scalar(
        select(func.count()).select_from(User).where(User.push_token.is_not(None))
    )
    if not settings.push_token and not any_user_tokens:
        raise HTTPException(status_code=503, detail="push ingestion not configured")
    user = _user_for_push_token(session, settings, x_push_token) if x_push_token else None
    if user is None:
        raise HTTPException(status_code=401, detail="bad or missing X-Push-Token")

    try:
        amount_pence = to_pence_lenient(body.amount)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"unparseable amount: {body.amount!r}")

    link = session.scalar(
        select(BankLink).where(BankLink.user_id == user.id, BankLink.provider == "push")
    )
    if link is None:
        link = BankLink(user_id=user.id, provider="push", link_ref=f"push-{user.id}")
        session.add(link)
        session.flush()

    match = mapping_set(session).map_descriptor(body.descriptor)
    tx = Transaction(
        user_id=user.id,
        bank_link_id=link.id,
        provider_tx_id=f"push-{uuid.uuid4().hex}",
        raw_descriptor=body.descriptor.strip(),
        amount_pence=amount_pence,
        currency=body.currency.upper(),
        settled_at=utcnow(),
        merchant_key=match.merchant_key if match else None,
        merchant_display=match.display_name if match else None,
        ticker=match.ticker if match else None,
        mapping_confidence=match.confidence if match else None,
    )
    session.add(tx)
    session.flush()

    evaluate(session)
    fund(session, request.app.state.funding)
    execute(session, request.app.state.broker)

    intent = session.scalar(
        select(InvestmentIntent).where(InvestmentIntent.transaction_id == tx.id)
    )
    if intent.state == "skipped":
        message = f"Skipped ({intent.skip_reason}): {tx.raw_descriptor}"
    elif intent.state == "filled":
        message = f"Invested {fmt_pounds(intent.amount_pence)} in {tx.merchant_display} [{intent.ticker}]"
    else:
        message = f"Queued {fmt_pounds(intent.amount_pence)} for {tx.merchant_display} ({intent.state})"
    return {
        "ok": True,
        "message": message,
        "state": intent.state,
        "amount": fmt_pounds(intent.amount_pence),
        "ticker": intent.ticker,
    }


# --- simulation & pipeline ------------------------------------------------------


@router.post("/simulate/purchase")
def simulate_purchase(
    body: SimulatedPurchase, request: Request, session: Session = Depends(get_session)
):
    bank = request.app.state.bank
    if not isinstance(bank, SimulatedBankFeed):
        raise HTTPException(status_code=400, detail="bank provider is not simulated")
    user = require_admin(current_user(request, session))
    link = session.scalar(
        select(BankLink).where(
            BankLink.user_id == user.id,
            BankLink.provider == "simulated",
            BankLink.status == "active",
        )
    )
    tx = bank.inject(link.link_ref, body.descriptor, to_pence(body.amount), currency=body.currency)
    return {
        "ok": True,
        "provider_tx_id": tx.provider_tx_id,
        "descriptor": tx.raw_descriptor,
        "amount": fmt_pounds(tx.amount_pence),
        "hint": "POST /run-cycle to process it",
    }


@router.post("/simulate/sample-day")
def simulate_sample_day(request: Request, session: Session = Depends(get_session)):
    bank = request.app.state.bank
    if not isinstance(bank, SimulatedBankFeed):
        raise HTTPException(status_code=400, detail="bank provider is not simulated")
    user = require_admin(current_user(request, session))
    link = session.scalar(
        select(BankLink).where(
            BankLink.user_id == user.id,
            BankLink.provider == "simulated",
            BankLink.status == "active",
        )
    )
    txs = bank.generate_sample_day(link.link_ref)
    return {
        "ok": True,
        "generated": [
            {"descriptor": t.raw_descriptor, "amount": fmt_pounds(t.amount_pence)} for t in txs
        ],
    }


@router.post("/run-cycle")
def run_cycle_endpoint(request: Request, session: Session = Depends(get_session)):
    summary = run_cycle(
        session,
        bank=request.app.state.bank,
        funding=request.app.state.funding,
        broker=request.app.state.broker,
    )
    return summary.to_dict()


def create_app(engine=None, bank=None, broker=None, funding=None, settings=None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = engine or make_engine(settings.db_url, encryption_key=db_encryption_key(settings))
    init_db(engine)
    session_factory = make_session_factory(engine)
    with session_factory() as session:
        owner = seed_demo(session)
        owner.is_admin = True  # the seeded account is the operator
        if settings.push_token and not owner.push_token:
            owner.push_token = settings.push_token  # adopt the legacy global token
        seed_mappings(session)
        session.commit()

    app = FastAPI(title="Micro Invest", version=__version__)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.bank = bank or build_bank(settings)
    app.state.broker = broker or build_broker(settings)
    app.state.funding = funding or build_funding(settings)
    app.include_router(router)
    from .dashboard import router as dashboard_router

    app.include_router(dashboard_router)

    if settings.auth_enabled:
        import secrets as pysecrets

        from fastapi.responses import JSONResponse, RedirectResponse

        from .auth import SESSION_COOKIE, router as auth_router, session_user_id

        app.state.session_secret = settings.session_secret or pysecrets.token_hex(32)
        app.include_router(auth_router)

        # Paths that carry their own protection or must stay reachable
        public_exact = {"/", "/ingest/push", "/links/callback", "/register"}

        @app.middleware("http")
        async def _auth_gate(request, call_next):
            path = request.url.path
            if path in public_exact or path.startswith("/login") or path == "/logout":
                return await call_next(request)
            user_id = session_user_id(app.state.session_secret, request.cookies.get(SESSION_COOKIE))
            if user_id is not None:
                request.state.user_id = user_id
                return await call_next(request)
            if path == "/app":
                return RedirectResponse("/login")
            return JSONResponse({"detail": "authentication required"}, status_code=401)

    return app
