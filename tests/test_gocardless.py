import httpx
import pytest

from microinvest.adapters.bank.gocardless import GoCardlessBankFeed, GoCardlessError

TOKEN_CALLS = {"count": 0}


def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/api/v2/token/new/" and request.method == "POST":
        TOKEN_CALLS["count"] += 1
        return httpx.Response(200, json={"access": "tok-123", "refresh": "ref-123"})
    assert request.headers.get("Authorization") == "Bearer tok-123"
    if path == "/api/v2/requisitions/" and request.method == "POST":
        return httpx.Response(
            201, json={"id": "req-9", "link": "https://ob.gocardless.com/psd2/start/req-9"}
        )
    if path == "/api/v2/requisitions/req-1/":
        return httpx.Response(200, json={"id": "req-1", "accounts": ["acc-1"]})
    if path == "/api/v2/accounts/acc-1/transactions/":
        return httpx.Response(
            200,
            json={
                "transactions": {
                    "booked": [
                        {
                            "internalTransactionId": "tx-1",
                            "transactionAmount": {"amount": "-100.00", "currency": "GBP"},
                            "creditorName": "AMAZON.CO.UK",
                            "bookingDate": "2026-07-01",
                        },
                        {
                            "transactionId": "tx-2",
                            "transactionAmount": {"amount": "25.00", "currency": "GBP"},
                            "remittanceInformationUnstructured": "SALARY JULY",
                            "bookingDateTime": "2026-07-02T09:00:00Z",
                        },
                        {
                            # no usable id -> dropped
                            "transactionAmount": {"amount": "-5.00", "currency": "GBP"},
                            "creditorName": "GREGGS",
                            "bookingDate": "2026-07-03",
                        },
                    ],
                    "pending": [],
                }
            },
        )
    return httpx.Response(404)


@pytest.fixture
def feed():
    TOKEN_CALLS["count"] = 0
    return GoCardlessBankFeed("sid", "skey", transport=httpx.MockTransport(handler))


def test_requires_credentials():
    with pytest.raises(GoCardlessError):
        GoCardlessBankFeed(None, None)


def test_fetch_parses_and_inverts_sign(feed):
    txs = feed.fetch_settled_transactions("req-1")
    assert len(txs) == 2  # id-less transaction dropped

    spend = txs[0]
    assert spend.provider_tx_id == "tx-1"
    assert spend.raw_descriptor == "AMAZON.CO.UK"
    assert spend.amount_pence == 10000  # bank -100.00 -> engine +£100 spend
    assert spend.currency == "GBP"
    assert spend.settled_at.year == 2026

    credit = txs[1]
    assert credit.amount_pence == -2500  # salary stays negative -> engine skips it
    assert credit.settled_at.hour == 9


def test_token_fetched_once_and_reused(feed):
    feed.fetch_settled_transactions("req-1")
    feed.fetch_settled_transactions("req-1")
    assert TOKEN_CALLS["count"] == 1


def test_create_requisition(feed):
    result = feed.create_requisition(redirect_url="http://localhost/docs", reference="user-1")
    assert result["requisition_id"] == "req-9"
    assert result["link"].startswith("https://ob.gocardless.com/")
