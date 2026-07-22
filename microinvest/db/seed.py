from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.mapping import SEED_MAPPINGS
from .models import BankLink, InstrumentMapping, Rules, User

DEMO_EMAIL = "demo@microinvest.local"
DEMO_LINK_REF = "demo-link-001"


def seed_mappings(session: Session) -> int:
    """Load the seed merchant->instrument table if the table is empty."""
    if session.scalar(select(func.count()).select_from(InstrumentMapping)):
        return 0
    for pattern, match in SEED_MAPPINGS:
        session.add(
            InstrumentMapping(
                pattern=pattern,
                merchant_key=match.merchant_key,
                display_name=match.display_name,
                ticker=match.ticker,
                confidence=match.confidence,
            )
        )
    session.flush()
    return len(SEED_MAPPINGS)


def seed_demo(session: Session) -> User:
    """Get-or-create the Phase 0 demo user with default rules and a simulated
    bank link. Idempotent."""
    user = session.scalar(select(User).where(User.email == DEMO_EMAIL))
    if user is not None:
        return user
    user = User(name="Demo User", email=DEMO_EMAIL)
    session.add(user)
    session.flush()
    session.add(Rules(user_id=user.id))
    session.add(BankLink(user_id=user.id, provider="simulated", link_ref=DEMO_LINK_REF))
    session.flush()
    return user
