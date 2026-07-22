import json

import httpx
import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from microinvest.adapters.bank.enablebanking import EnableBankingFeed, EnableBankingError


@pytest.fixture(scope="module")
def private_key_pem():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()


SEEN_TOKENS: list[str] = []


def handler(request: httpx.Request) -> httpx.Response:
    auth = request.headers.get("Authorization", "")
    assert auth.startswith("Bearer ")
    SEEN_TOKENS.append(auth.removeprefix("Bearer "))

    path = request.url.path
    if path == "/auth" and request.method == "POST":
        payload = json.loads(request.content)
        assert payload["aspsp"] == {"name": "Barclays", "country": "GB"}
        assert payload["redirect_url"] == "http://127.0.0.1:8000/links/callback"
        assert payload["psu_type"] == "personal"
        return httpx.Response(
            200,
            json={"url": "https://auth.enablebanking.com/ais/start?sessionid=a1", "authorization_id": "a1"},
        )
    if path == "/sessions" and request.method == "POST":
        assert json.loads(request.content) == {"code": "code-123"}
        return httpx.Response(
            200, json={"session_id": "sess-1", "accounts": [{"uid": "acc-1"}]}
        )
    if path == "/sessions/sess-1":
        return httpx.Response(
            200, json={"session_id": "sess-1", "accounts": ["acc-1"], "status": "AUTHORIZED"}
        )
    if path == "/accounts/acc-1/transactions":
        assert request.url.params["transaction_status"] == "BOOK"
        if request.url.params.get("continuation_key") == "page2":
            return httpx.Response(
                200,
                json={
                    "transactions": [
                        {
                            # only remittance info, no creditor name
                            "entry_reference": "er-3",
                            "status": "BOOK",
                            "credit_debit_indicator": "DBIT",
                            "transaction_amount": {"amount": "18.40", "currency": "GBP"},
                            "remittance_information": ["DOMINOS PIZZA LEEDS"],
                            "booking_date": "2026-07-03",
                        },
                        {
                            # pending -> dropped even if the filter leaked it
                            "entry_reference": "er-4",
                            "status": "PDNG",
                            "credit_debit_indicator": "DBIT",
                            "transaction_amount": {"amount": "9.99", "currency": "GBP"},
                            "creditor": {"name": "TESCO"},
                            "booking_date": "2026-07-04",
                        },
                        {
                            # no usable id -> dropped
                            "status": "BOOK",
                            "credit_debit_indicator": "DBIT",
                            "transaction_amount": {"amount": "5.00", "currency": "GBP"},
                            "creditor": {"name": "GREGGS"},
                            "booking_date": "2026-07-04",
                        },
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "transactions": [
                    {
                        "entry_reference": "er-1",
                        "status": "BOOK",
                        "credit_debit_indicator": "DBIT",
                        "transaction_amount": {"amount": "100.00", "currency": "GBP"},
                        "creditor": {"name": "AMAZON.CO.UK"},
                        "booking_date": "2026-07-01",
                    },
                    {
                        "transaction_id": "tx-2",
                        "status": "BOOK",
                        "credit_debit_indicator": "CRDT",
                        "transaction_amount": {"amount": "25.00", "currency": "GBP"},
                        "remittance_information": ["SALARY JULY"],
                        "booking_date": "2026-07-02",
                    },
                ],
                "continuation_key": "page2",
            },
        )
    return httpx.Response(404)


@pytest.fixture
def feed(private_key_pem):
    SEEN_TOKENS.clear()
    return EnableBankingFeed(
        "app-id-1", private_key_pem, transport=httpx.MockTransport(handler)
    )


def test_requires_credentials():
    with pytest.raises(EnableBankingError):
        EnableBankingFeed(None, None)


def test_jwt_carries_application_id_as_kid(feed):
    feed.fetch_settled_transactions("sess-1")
    header = pyjwt.get_unverified_header(SEEN_TOKENS[0])
    assert header["kid"] == "app-id-1"
    assert header["alg"] == "RS256"


def test_token_reused_across_requests(feed):
    feed.fetch_settled_transactions("sess-1")
    feed.fetch_settled_transactions("sess-1")
    assert len(set(SEEN_TOKENS)) == 1  # one JWT minted, reused within its TTL


def test_fetch_paginates_and_parses_direction(feed):
    txs = feed.fetch_settled_transactions("sess-1")
    assert [t.provider_tx_id for t in txs] == ["er-1", "tx-2", "er-3"]

    amazon = txs[0]
    assert amazon.raw_descriptor == "AMAZON.CO.UK"
    assert amazon.amount_pence == 10000  # DBIT -> spend, positive for the engine
    assert amazon.currency == "GBP"
    assert amazon.settled_at.day == 1

    salary = txs[1]
    assert salary.amount_pence == -2500  # CRDT -> money in, engine skips it

    dominos = txs[2]
    assert dominos.raw_descriptor == "DOMINOS PIZZA LEEDS"  # from remittance info
    assert dominos.amount_pence == 1840


def test_start_auth_and_create_session(feed):
    result = feed.start_auth(
        redirect_url="http://127.0.0.1:8000/links/callback", bank_name="Barclays"
    )
    assert result["authorization_id"] == "a1"
    assert result["url"].startswith("https://auth.enablebanking.com/")

    session = feed.create_session("code-123")
    assert session["session_id"] == "sess-1"
    assert session["account_uids"] == ["acc-1"]
