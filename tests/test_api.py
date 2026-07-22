import pytest
from fastapi.testclient import TestClient

from microinvest.adapters.bank.simulated import SimulatedBankFeed
from microinvest.adapters.broker.simulated import SimulatedBroker
from microinvest.api.main import create_app
from microinvest.config import Settings
from microinvest.db.database import make_engine
from microinvest.workers.funding import WalletFunding


@pytest.fixture
def client():
    """Default product configuration: seamless auto-pull funding."""
    app = create_app(
        engine=make_engine("sqlite:///:memory:"),
        bank=SimulatedBankFeed(seed=7),
        broker=SimulatedBroker(),
        settings=Settings(),
    )
    return TestClient(app)


@pytest.fixture
def wallet_client():
    """Opt-in wallet mode (pre-funded test mode)."""
    app = create_app(
        engine=make_engine("sqlite:///:memory:"),
        bank=SimulatedBankFeed(seed=7),
        broker=SimulatedBroker(),
        funding=WalletFunding(),
        settings=Settings(funding_mode="wallet"),
    )
    return TestClient(app)


def test_default_rules(client):
    rules = client.get("/rules").json()
    assert rules["invest_pct"] == 10.0
    assert rules["monthly_cap"] is None
    assert rules["paused"] is False
    assert "per_tx_cap" not in rules  # purchase cap removed by design


def test_seamless_flow_no_topup_needed(client):
    r = client.post(
        "/simulate/purchase", json={"descriptor": "AMAZON.CO.UK*ORDER", "amount": "100.00"}
    )
    assert r.status_code == 200

    summary = client.post("/run-cycle").json()
    assert summary["ingested"] == 1
    assert summary["funded"] == "10.00"  # pulled automatically, no wallet involved
    assert summary["intents_deferred"] == 0

    portfolio = client.get("/portfolio").json()
    assert portfolio["invested_cost"] == "10.00"
    assert portfolio["cash_available"] == "0.00"
    assert len(portfolio["positions"]) == 1
    assert portfolio["positions"][0]["ticker"] == "AMZN"
    assert portfolio["positions"][0]["cost"] == "10.00"


def test_parent_company_mapping_over_api(client):
    client.post("/simulate/purchase", json={"descriptor": "COSTA COFFEE 40112", "amount": "41.00"})
    client.post("/run-cycle")

    portfolio = client.get("/portfolio").json()
    assert portfolio["positions"][0]["ticker"] == "KO"  # Costa -> Coca-Cola
    assert "Coca-Cola" in portfolio["positions"][0]["name"]
    assert portfolio["positions"][0]["cost"] == "4.10"


def test_wallet_mode_defers_then_fills_after_topup(wallet_client):
    wallet_client.post(
        "/simulate/purchase", json={"descriptor": "AMAZON.CO.UK*ORDER", "amount": "50.00"}
    )
    summary = wallet_client.post("/run-cycle").json()
    assert summary["intents_deferred"] == 1
    assert summary["orders"] == 0

    wallet_client.post("/wallet/topup", json={"amount": "10.00"})
    summary = wallet_client.post("/run-cycle").json()
    assert summary["intents_filled"] == 1

    wallet = wallet_client.get("/wallet").json()
    assert wallet["available"] == "5.00"
    assert wallet["invested"] == "5.00"


def test_slider_update_changes_investment(client):
    r = client.put("/rules", json={"invest_pct": 5})
    assert r.json()["invest_pct"] == 5.0

    client.post("/simulate/purchase", json={"descriptor": "AMAZON.CO.UK*ORDER", "amount": "50.00"})
    client.post("/run-cycle")

    portfolio = client.get("/portfolio").json()
    assert portfolio["positions"][0]["cost"] == "2.50"  # 5% of £50


def test_pause_skips_purchases(client):
    client.post("/rules/pause")
    client.post("/simulate/purchase", json={"descriptor": "NETFLIX.COM", "amount": "15.99"})
    summary = client.post("/run-cycle").json()

    assert summary["intents_created"] == 0
    assert summary["intents_skipped"] == 1

    intents = client.get("/intents").json()
    assert intents[0]["state"] == "skipped"
    assert intents[0]["reason"] == "paused"


def test_transactions_show_intent_outcomes(client):
    client.post("/simulate/purchase", json={"descriptor": "GREGGS 0871 LEEDS", "amount": "3.50"})
    client.post("/run-cycle")

    txs = client.get("/transactions").json()
    assert txs[0]["merchant"] == "Greggs"
    assert txs[0]["intent"]["amount"] == "1.00"  # 35p rounded up to the £1 minimum


def test_custom_mapping_via_api(client):
    mappings = client.get("/mappings").json()
    assert len(mappings) >= 12  # seed table loaded

    r = client.post(
        "/mappings",
        json={"pattern": "THE LOCAL COFFEE", "display_name": "Local Coffee", "ticker": "SBUX"},
    )
    assert r.json()["ok"] is True

    client.post("/simulate/purchase", json={"descriptor": "THE LOCAL COFFEE CO", "amount": "28.00"})
    client.post("/run-cycle")

    portfolio = client.get("/portfolio").json()
    assert portfolio["positions"][0]["ticker"] == "SBUX"
    assert portfolio["positions"][0]["cost"] == "2.80"


def test_invalid_mapping_regex_rejected(client):
    r = client.post(
        "/mappings", json={"pattern": "([bad", "display_name": "Bad", "ticker": "BAD"}
    )
    assert r.status_code == 422


def test_gocardless_link_requires_gocardless_bank(client):
    r = client.post("/links/gocardless", json={})
    assert r.status_code == 400
