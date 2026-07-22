import pytest
from fastapi.testclient import TestClient

from microinvest.adapters.bank.simulated import SimulatedBankFeed
from microinvest.adapters.broker.simulated import SimulatedBroker
from microinvest.api.main import create_app
from microinvest.config import Settings
from microinvest.core.money import to_pence_lenient
from microinvest.db.database import make_engine

TOKEN = "test-push-token-123"


@pytest.fixture
def client():
    app = create_app(
        engine=make_engine("sqlite:///:memory:"),
        bank=SimulatedBankFeed(seed=7),
        broker=SimulatedBroker(),
        settings=Settings(push_token=TOKEN),
    )
    return TestClient(app)


def test_lenient_amount_parsing():
    assert to_pence_lenient("£4.10") == 410
    assert to_pence_lenient("4.10") == 410
    assert to_pence_lenient(" 4.10 GBP ") == 410
    assert to_pence_lenient("4,10") == 410  # continental comma
    assert to_pence_lenient("1,234.50") == 123450
    assert to_pence_lenient(4.1) == 410


def test_push_requires_token(client):
    r = client.post("/ingest/push", json={"descriptor": "COSTA", "amount": "4.10"})
    assert r.status_code == 401

    r = client.post(
        "/ingest/push",
        json={"descriptor": "COSTA", "amount": "4.10"},
        headers={"X-Push-Token": "wrong"},
    )
    assert r.status_code == 401


def test_push_invests_instantly(client):
    r = client.post(
        "/ingest/push",
        json={"descriptor": "COSTA COFFEE 40112", "amount": "£41.00"},
        headers={"X-Push-Token": TOKEN},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "filled"
    assert body["ticker"] == "KO"  # Costa -> Coca-Cola parent mapping
    assert body["amount"] == "4.10"
    assert "Invested" in body["message"]

    portfolio = client.get("/portfolio").json()
    assert portfolio["positions"][0]["ticker"] == "KO"
    assert portfolio["positions"][0]["cost"] == "4.10"


def test_push_unmapped_reports_skip(client):
    r = client.post(
        "/ingest/push",
        json={"descriptor": "THE LOCAL COFFEE CO", "amount": "2.80"},
        headers={"X-Push-Token": TOKEN},
    )
    body = r.json()
    assert body["state"] == "skipped"
    assert "Skipped" in body["message"]


def test_push_unconfigured_returns_503():
    app = create_app(
        engine=make_engine("sqlite:///:memory:"),
        bank=SimulatedBankFeed(seed=7),
        broker=SimulatedBroker(),
        settings=Settings(),  # no push_token
    )
    r = TestClient(app).post(
        "/ingest/push",
        json={"descriptor": "COSTA", "amount": "4.10"},
        headers={"X-Push-Token": "anything"},
    )
    assert r.status_code == 503


def test_push_sub_minimum_rounds_up(client):
    r = client.post(
        "/ingest/push",
        json={"descriptor": "GREGGS 0871 LEEDS", "amount": "£3.50"},
        headers={"X-Push-Token": TOKEN},
    )
    body = r.json()
    assert body["amount"] == "1.00"  # 35p rounded up to the £1 minimum
    assert body["ticker"] == "GRG.L"
