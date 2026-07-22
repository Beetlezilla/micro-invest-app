import json

import httpx
import pytest

from microinvest.adapters.bank.plaid import PlaidBankFeed, PlaidError


def handler(request: httpx.Request) -> httpx.Response:
    payload = json.loads(request.content)
    assert payload["client_id"] == "cid" and payload["secret"] == "sec"
    path = request.url.path
    if path == "/sandbox/public_token/create":
        return httpx.Response(200, json={"public_token": "public-sandbox-1"})
    if path == "/item/public_token/exchange":
        assert payload["public_token"] == "public-sandbox-1"
        return httpx.Response(200, json={"access_token": "access-sandbox-1", "item_id": "item-1"})
    if path == "/transactions/get":
        assert payload["access_token"] == "access-sandbox-1"
        if payload["options"]["offset"] == 0:
            return httpx.Response(
                200,
                json={
                    "total_transactions": 3,
                    "transactions": [
                        {
                            "transaction_id": "ptx-1",
                            "name": "Uber 063015 SF**POOL**",
                            "merchant_name": "Uber",
                            "amount": 5.4,
                            "iso_currency_code": "GBP",
                            "date": "2026-07-01",
                            "pending": False,
                        },
                        {
                            "transaction_id": "ptx-2",
                            "name": "INTRST PYMNT",
                            "amount": -4.22,  # money in -> engine will skip
                            "iso_currency_code": "GBP",
                            "date": "2026-07-02",
                            "pending": False,
                        },
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "total_transactions": 3,
                "transactions": [
                    {
                        "transaction_id": "ptx-3",
                        "name": "STARBUCKS STORE 101",
                        "merchant_name": "Starbucks",
                        "amount": 4.33,
                        "iso_currency_code": "GBP",
                        "date": "2026-07-03",
                        "pending": True,  # pending -> dropped
                    }
                ],
            },
        )
    if path == "/link/token/create":
        return httpx.Response(200, json={"link_token": "link-sandbox-1"})
    return httpx.Response(400, json={"error_code": "UNKNOWN", "error_message": "nope"})


@pytest.fixture
def feed():
    return PlaidBankFeed("cid", "sec", transport=httpx.MockTransport(handler))


def test_requires_credentials():
    with pytest.raises(PlaidError):
        PlaidBankFeed(None, None)


def test_sandbox_link_shortcut(feed):
    assert feed.create_sandbox_access_token() == "access-sandbox-1"


def test_fetch_paginates_filters_pending_and_keeps_sign(feed):
    txs = feed.fetch_settled_transactions("access-sandbox-1")
    assert [t.provider_tx_id for t in txs] == ["ptx-1", "ptx-2"]  # pending ptx-3 dropped

    uber = txs[0]
    assert uber.raw_descriptor == "Uber"  # merchant_name preferred over raw name
    assert uber.amount_pence == 540  # Plaid positive = spend, no inversion
    assert uber.currency == "GBP"

    interest = txs[1]
    assert interest.amount_pence == -422  # money in stays negative -> engine skips


def test_error_carries_plaid_code(feed):
    with pytest.raises(PlaidError) as err:
        feed._post("/bogus", {})
    assert err.value.error_code == "UNKNOWN"


def test_link_token_for_production_flow(feed):
    assert feed.create_link_token("user-1") == "link-sandbox-1"
