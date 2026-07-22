from sqlalchemy import select

from microinvest.db.models import InstrumentMapping, InvestmentIntent
from microinvest.db.seed import DEMO_LINK_REF, seed_mappings
from microinvest.workers.pipeline import run_cycle


def test_seed_mappings_is_idempotent(session):
    first = seed_mappings(session)
    second = seed_mappings(session)
    assert first > 0
    assert second == 0


def test_user_added_mapping_is_applied(session, user, bank, broker, pull_funding):
    seed_mappings(session)
    session.add(
        InstrumentMapping(
            pattern=r"THE LOCAL COFFEE",
            merchant_key="local_coffee",
            display_name="Local Coffee Collective",
            ticker="SBUX",
            confidence=0.9,
            source="user",
        )
    )
    session.commit()

    bank.inject(DEMO_LINK_REF, "THE LOCAL COFFEE CO", 2800)  # was unmapped before
    summary = run_cycle(session, bank=bank, funding=pull_funding, broker=broker)

    assert summary.intents_created == 1
    intent = session.scalars(select(InvestmentIntent)).one()
    assert intent.ticker == "SBUX"


def test_disabled_mapping_is_ignored(session, user, bank, broker, pull_funding):
    seed_mappings(session)
    row = session.scalar(
        select(InstrumentMapping).where(InstrumentMapping.pattern == r"AMZN|AMAZON")
    )
    row.enabled = False
    session.commit()

    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)
    summary = run_cycle(session, bank=bank, funding=pull_funding, broker=broker)

    assert summary.intents_created == 0
    intent = session.scalars(select(InvestmentIntent)).one()
    assert intent.skip_reason == "unmapped_merchant"


def test_empty_table_falls_back_to_seed_list(session, user, bank, broker, pull_funding):
    # no seed_mappings() call — table is empty
    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)
    summary = run_cycle(session, bank=bank, funding=pull_funding, broker=broker)
    assert summary.intents_created == 1
