import pytest
from fastapi.testclient import TestClient

from microinvest.adapters.bank.simulated import SimulatedBankFeed
from microinvest.adapters.broker.simulated import SimulatedBroker
from microinvest.api.auth import totp_code
from microinvest.api.main import create_app
from microinvest.config import Settings
from microinvest.db.database import make_engine

PUSH_TOKEN = "push-token-abc"
PASSWORD = "correct-horse-battery"


@pytest.fixture
def client():
    app = create_app(
        engine=make_engine("sqlite:///:memory:"),
        bank=SimulatedBankFeed(seed=7),
        broker=SimulatedBroker(),
        settings=Settings(
            auth_enabled=True, session_secret="test-session-secret", push_token=PUSH_TOKEN
        ),
    )
    return TestClient(app)


def _enroll(client) -> str:
    """Run first-time setup; returns the TOTP secret."""
    return client.post("/login/setup", json={"password": PASSWORD}).json()["totp_secret"]


def test_data_routes_locked_without_session(client):
    assert client.get("/portfolio").status_code == 401
    assert client.get("/transactions").status_code == 401
    assert client.post("/run-cycle").status_code == 401
    assert client.get("/docs").status_code == 401  # API docs gated too


def test_app_redirects_to_login(client):
    r = client.get("/app", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert r.headers["location"] == "/login"


def test_push_endpoint_bypasses_session_gate(client):
    r = client.post(
        "/ingest/push",
        json={"descriptor": "GREGGS 0871", "amount": "3.50"},
        headers={"X-Push-Token": PUSH_TOKEN},
    )
    assert r.status_code == 200  # its own token is its auth


def test_full_mfa_flow(client):
    secret = _enroll(client)

    # password alone is not enough
    r = client.post("/login", json={"password": PASSWORD, "code": "000000"})
    assert r.status_code == 401

    # wrong password with right code is not enough
    r = client.post("/login", json={"password": "wrong", "code": totp_code(secret)})
    assert r.status_code == 401

    # both factors -> session cookie -> data access
    r = client.post("/login", json={"password": PASSWORD, "code": totp_code(secret)})
    assert r.status_code == 200
    assert client.get("/portfolio").status_code == 200


def test_setup_only_runs_once(client):
    _enroll(client)
    r = client.post("/login/setup", json={"password": "another-password-1"})
    assert r.status_code == 403


def test_login_rate_limited(client):
    _enroll(client)
    for _ in range(5):
        client.post("/login", json={"password": "wrong", "code": "000000"})
    r = client.post("/login", json={"password": "wrong", "code": "000000"})
    assert r.status_code == 429
