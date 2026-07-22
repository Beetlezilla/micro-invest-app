import pytest
from fastapi.testclient import TestClient

from microinvest.adapters.bank.simulated import SimulatedBankFeed
from microinvest.adapters.broker.simulated import SimulatedBroker
from microinvest.api.auth import totp_code
from microinvest.api.main import create_app
from microinvest.config import Settings
from microinvest.db.database import make_engine

OWNER_PW = "owner-password-123"
TESTER_PW = "tester-password-456"
OWNER_PUSH = "owner-global-push-token"


@pytest.fixture
def app():
    return create_app(
        engine=make_engine("sqlite:///:memory:"),
        bank=SimulatedBankFeed(seed=7),
        broker=SimulatedBroker(),
        settings=Settings(
            auth_enabled=True, session_secret="test-secret", push_token=OWNER_PUSH
        ),
    )


@pytest.fixture
def owner(app):
    """Owner client: bootstraps the account and signs in."""
    client = TestClient(app)
    secret = client.post("/login/setup", json={"password": OWNER_PW}).json()["totp_secret"]
    client.post("/login", json={"password": OWNER_PW, "code": totp_code(secret)})
    return client


def _register_and_login(app, owner, email="tester@example.com", name="Tess"):
    invite = owner.post("/admin/invites").json()["code"]
    client = TestClient(app)
    reg = client.post(
        "/register",
        json={"invite_code": invite, "name": name, "email": email, "password": TESTER_PW},
    ).json()
    client.post(
        "/login",
        json={"email": email, "password": TESTER_PW, "code": totp_code(reg["totp_secret"])},
    )
    return client, reg


def test_registration_requires_valid_invite(app, owner):
    client = TestClient(app)
    r = client.post(
        "/register",
        json={"invite_code": "MI-NOPE99", "name": "X", "email": "x@example.com",
              "password": "long-enough-pw"},
    )
    assert r.status_code == 403


def test_invite_codes_are_single_use(app, owner):
    invite = owner.post("/admin/invites").json()["code"]
    client = TestClient(app)
    first = client.post(
        "/register",
        json={"invite_code": invite, "name": "A", "email": "a@example.com",
              "password": "long-enough-pw"},
    )
    assert first.status_code == 200
    second = client.post(
        "/register",
        json={"invite_code": invite, "name": "B", "email": "b@example.com",
              "password": "long-enough-pw"},
    )
    assert second.status_code == 403


def test_portfolios_are_hermetically_separate(app, owner):
    tester, reg = _register_and_login(app, owner)

    # owner's purchase arrives via the owner's (legacy global) push token
    owner.post("/ingest/push", json={"descriptor": "AMAZON.CO.UK*ORDER", "amount": "100.00"},
               headers={"X-Push-Token": OWNER_PUSH})
    # tester's purchase arrives via their personal token
    tester.post("/ingest/push", json={"descriptor": "GREGGS 0871 LEEDS", "amount": "3.50"},
                headers={"X-Push-Token": reg["push_token"]})

    owner_p = owner.get("/portfolio").json()
    tester_p = tester.get("/portfolio").json()
    assert [x["ticker"] for x in owner_p["positions"]] == ["AMZN"]
    assert [x["ticker"] for x in tester_p["positions"]] == ["GRG.L"]

    owner_txs = owner.get("/transactions").json()
    tester_txs = tester.get("/transactions").json()
    assert all("GREGGS" not in t["descriptor"] for t in owner_txs)
    assert all("AMAZON" not in t["descriptor"] for t in tester_txs)


def test_rules_are_per_user(app, owner):
    tester, _ = _register_and_login(app, owner)
    tester.put("/rules", json={"invest_pct": 3})
    assert tester.get("/rules").json()["invest_pct"] == 3.0
    assert owner.get("/rules").json()["invest_pct"] == 10.0  # untouched


def test_admin_endpoints_are_gated(app, owner):
    tester, _ = _register_and_login(app, owner)
    assert tester.post("/admin/invites").status_code == 403
    assert tester.get("/admin/invites").status_code == 403
    assert tester.post(
        "/mappings", json={"pattern": "X", "display_name": "X", "ticker": "X"}
    ).status_code == 403
    assert tester.post(
        "/simulate/purchase", json={"descriptor": "COSTA", "amount": "4.10"}
    ).status_code == 403
    # owner can do all of these
    assert owner.post("/admin/invites").status_code == 200


def test_admin_full_visibility_is_audit_logged(app, owner):
    tester, reg = _register_and_login(app, owner)
    tester.post("/ingest/push", json={"descriptor": "GREGGS 0871 LEEDS", "amount": "3.50"},
                headers={"X-Push-Token": reg["push_token"]})

    users = owner.get("/admin/users").json()
    target = next(u for u in users if u["email"] == "tester@example.com")
    assert target["transactions"] == 1

    p = owner.get(f"/admin/users/{target['id']}/portfolio").json()
    assert p["positions"][0]["ticker"] == "GRG.L"
    txs = owner.get(f"/admin/users/{target['id']}/transactions").json()
    assert "GREGGS" in txs[0]["descriptor"]

    # both views were audit-logged
    audit = owner.get("/admin/audit").json()
    assert {a["action"] for a in audit} == {"view_portfolio", "view_transactions"}
    assert all(a["target"] == "Tess" for a in audit)

    # none of it is reachable by a member
    assert tester.get("/admin/users").status_code == 403
    assert tester.get(f"/admin/users/{target['id']}/portfolio").status_code == 403
    assert tester.get("/admin/audit").status_code == 403


def test_bad_push_token_rejected(app, owner):
    client = TestClient(app)
    r = client.post("/ingest/push", json={"descriptor": "COSTA", "amount": "4.10"},
                    headers={"X-Push-Token": "not-a-real-token"})
    assert r.status_code == 401


def test_duplicate_email_rejected(app, owner):
    _register_and_login(app, owner, email="dup@example.com")
    invite = owner.post("/admin/invites").json()["code"]
    r = TestClient(app).post(
        "/register",
        json={"invite_code": invite, "name": "D", "email": "dup@example.com",
              "password": "long-enough-pw"},
    )
    assert r.status_code == 409
