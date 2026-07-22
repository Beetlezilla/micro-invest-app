from sqlalchemy import select

from microinvest.core.ledger import CASH_RESERVED, EXTERNAL, INVESTED
from microinvest.db.models import InvestmentIntent, Rules
from microinvest.db.queries import cash_balances, positions
from microinvest.db.seed import DEMO_LINK_REF
from microinvest.workers.pipeline import run_cycle


def test_100_pound_amazon_order_becomes_10_pounds_of_amzn(session, user, bank, broker, pull_funding):
    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)

    summary = run_cycle(session, bank=bank, funding=pull_funding, broker=broker)

    assert summary.ingested == 1
    assert summary.intents_created == 1
    assert summary.funded_pence == 1000
    assert summary.orders == 1

    intent = session.scalars(select(InvestmentIntent)).one()
    assert intent.state == "filled"
    assert intent.ticker == "AMZN"
    assert intent.amount_pence == 1000

    pos = positions(session, user.id)
    assert len(pos) == 1
    assert pos[0]["ticker"] == "AMZN"
    assert pos[0]["cost_pence"] == 1000
    assert pos[0]["quantity_micro"] == 57143  # £10 at £175/share


def test_other_providers_links_are_ignored(session, user, bank, broker, pull_funding):
    from microinvest.db.models import BankLink

    # a link belonging to a different provider must never be fetched through
    # the active bank adapter (it would reject the foreign link_ref)
    session.add(BankLink(user_id=user.id, provider="plaid", link_ref="access-sandbox-xyz"))
    session.commit()

    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)
    summary = run_cycle(session, bank=bank, funding=pull_funding, broker=broker)
    assert summary.ingested == 1  # simulated link fetched, plaid link ignored


def test_no_purchase_cap(session, user, bank, broker, pull_funding):
    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 100000)  # £1,000 order

    run_cycle(session, bank=bank, funding=pull_funding, broker=broker)

    intent = session.scalars(select(InvestmentIntent)).one()
    assert intent.amount_pence == 10000  # full 10% = £100, uncapped


def test_ledger_invariants_hold(session, user, bank, broker, pull_funding):
    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)
    bank.inject(DEMO_LINK_REF, "NETFLIX.COM", 1599)
    run_cycle(session, bank=bank, funding=pull_funding, broker=broker)

    balances = cash_balances(session, user.id)
    assert balances[EXTERNAL] == -(1000 + 159)
    assert balances.get(CASH_RESERVED, 0) == 0  # everything reserved got invested
    assert balances[INVESTED] == 1159


def test_reingesting_the_same_feed_never_double_invests(session, user, bank, broker, pull_funding):
    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)
    run_cycle(session, bank=bank, funding=pull_funding, broker=broker)
    summary = run_cycle(session, bank=bank, funding=pull_funding, broker=broker)

    assert summary.ingested == 0
    assert summary.intents_created == 0
    assert len(session.scalars(select(InvestmentIntent)).all()) == 1


def test_unmapped_merchant_is_skipped_with_reason(session, user, bank, broker, pull_funding):
    bank.inject(DEMO_LINK_REF, "THE LOCAL COFFEE CO", 280)
    summary = run_cycle(session, bank=bank, funding=pull_funding, broker=broker)

    assert summary.intents_created == 0
    assert summary.intents_skipped == 1
    intent = session.scalars(select(InvestmentIntent)).one()
    assert intent.state == "skipped"
    assert intent.skip_reason == "unmapped_merchant"


def test_intents_batch_into_one_order_per_ticker(session, user, bank, broker, pull_funding):
    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)  # £10 intent
    bank.inject(DEMO_LINK_REF, "AMZNMktp GB", 5000)  # £5 intent, same ticker
    summary = run_cycle(session, bank=bank, funding=pull_funding, broker=broker)

    assert summary.intents_created == 2
    assert summary.orders == 1  # both AMZN intents aggregated
    pos = positions(session, user.id)
    assert pos[0]["cost_pence"] == 1500


def test_slider_change_applies_to_new_purchases(session, user, bank, broker, pull_funding):
    rules = session.get(Rules, user.id)
    rules.invest_pct_bps = 500  # 5%
    session.commit()

    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)
    run_cycle(session, bank=bank, funding=pull_funding, broker=broker)

    intent = session.scalars(select(InvestmentIntent)).one()
    assert intent.amount_pence == 500
