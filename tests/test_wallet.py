from sqlalchemy import select

from microinvest.core.ledger import CASH_AVAILABLE, CASH_RESERVED, EXTERNAL, INVESTED
from microinvest.db.models import InvestmentIntent
from microinvest.db.queries import cash_balances
from microinvest.db.seed import DEMO_LINK_REF
from microinvest.workers.funding import topup
from microinvest.workers.pipeline import run_cycle


def test_topup_credits_the_wallet(session, user):
    balance = topup(session, user.id, 2000)
    assert balance == 2000
    balances = cash_balances(session, user.id)
    assert balances[CASH_AVAILABLE] == 2000
    assert balances[EXTERNAL] == -2000


def test_empty_wallet_defers_instead_of_failing(session, user, bank, broker, wallet_funding):
    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)

    summary = run_cycle(session, bank=bank, funding=wallet_funding, broker=broker)
    assert summary.intents_deferred == 1
    assert summary.funding_batches == 0
    assert summary.orders == 0

    intent = session.scalars(select(InvestmentIntent)).one()
    assert intent.state == "proposed"  # still waiting, not failed

    topup(session, user.id, 2000)
    summary = run_cycle(session, bank=bank, funding=wallet_funding, broker=broker)
    assert summary.intents_filled == 1

    balances = cash_balances(session, user.id)
    assert balances[CASH_AVAILABLE] == 1000  # £20 - £10
    assert balances[INVESTED] == 1000


def test_partial_wallet_funds_oldest_first(session, user, bank, broker, wallet_funding):
    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)  # £10 intent (older)
    bank.inject(DEMO_LINK_REF, "NETFLIX.COM", 5000)  # £5 intent (newer)
    topup(session, user.id, 1200)  # only covers the first

    summary = run_cycle(session, bank=bank, funding=wallet_funding, broker=broker)

    assert summary.funded_pence == 1000
    assert summary.intents_deferred == 1
    states = {
        i.ticker: i.state for i in session.scalars(select(InvestmentIntent))
    }
    assert states["AMZN"] == "filled"
    assert states["NFLX"] == "proposed"


def test_wallet_ledger_invariant(session, user, bank, broker, wallet_funding):
    topup(session, user.id, 5000)
    bank.inject(DEMO_LINK_REF, "AMAZON.CO.UK*ORDER", 10000)
    run_cycle(session, bank=bank, funding=wallet_funding, broker=broker)

    balances = cash_balances(session, user.id)
    assert balances[EXTERNAL] == -(
        balances.get(CASH_AVAILABLE, 0)
        + balances.get(CASH_RESERVED, 0)
        + balances.get(INVESTED, 0)
    )
