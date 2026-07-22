import pytest

from microinvest.adapters.bank.simulated import SimulatedBankFeed


@pytest.fixture(autouse=True)
def _clear_auth_rate_limit():
    """The login rate-limiter is module-level and keyed by client IP; every
    TestClient shares one fake IP, so failures leak across tests without this."""
    from microinvest.api import auth

    auth._failures.clear()
    yield
    auth._failures.clear()
from microinvest.adapters.broker.simulated import SimulatedBroker
from microinvest.adapters.payments.simulated import SimulatedPayments
from microinvest.db.database import init_db, make_engine, make_session_factory
from microinvest.db.seed import seed_demo
from microinvest.workers.funding import PullFunding, WalletFunding


@pytest.fixture
def engine():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    return engine


@pytest.fixture
def session(engine):
    factory = make_session_factory(engine)
    with factory() as session:
        yield session


@pytest.fixture
def user(session):
    user = seed_demo(session)
    session.commit()
    return user


@pytest.fixture
def bank():
    return SimulatedBankFeed(seed=1)


@pytest.fixture
def broker():
    return SimulatedBroker()


@pytest.fixture
def pull_funding():
    return PullFunding(SimulatedPayments())


@pytest.fixture
def wallet_funding():
    return WalletFunding()
