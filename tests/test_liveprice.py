import httpx
import pytest

from microinvest.adapters.broker.base import UnknownInstrument
from microinvest.adapters.broker.liveprice import LivePricedBroker

CALLS = {"count": 0}


def quote(price, currency):
    return httpx.Response(
        200,
        json={"chart": {"result": [{"meta": {"regularMarketPrice": price, "currency": currency}}], "error": None}},
    )


def handler(request: httpx.Request) -> httpx.Response:
    CALLS["count"] += 1
    symbol = request.url.path.rsplit("/", 1)[-1]
    if symbol == "AMZN":
        return quote(220.0, "USD")
    if symbol == "TSCO.L":
        return quote(385.25, "GBp")
    if symbol == "GBPUSD=X":
        return quote(1.25, "USD")
    if symbol == "BROKEN":
        return httpx.Response(500)
    return httpx.Response(404)


@pytest.fixture
def broker():
    CALLS["count"] = 0
    return LivePricedBroker(transport=httpx.MockTransport(handler))


def test_lse_quote_is_already_pence(broker):
    assert broker.latest_price_pence("TSCO.L") == 385


def test_usd_quote_converted_via_live_fx(broker):
    # $220 at 1.25 USD/GBP = £176 = 17600p
    assert broker.latest_price_pence("AMZN") == 17600


def test_prices_cached_within_ttl(broker):
    broker.latest_price_pence("TSCO.L")
    first = CALLS["count"]
    broker.latest_price_pence("TSCO.L")
    assert CALLS["count"] == first  # served from cache, no new HTTP


def test_failure_falls_back_to_static_table(broker):
    # BROKEN isn't in the fallback table -> error; a known ticker with a dead
    # feed serves the static price instead of crashing
    with pytest.raises(UnknownInstrument):
        LivePricedBroker(
            transport=httpx.MockTransport(lambda r: httpx.Response(500)), fallback_prices={}
        ).latest_price_pence("BROKEN")

    dead_feed = LivePricedBroker(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert dead_feed.latest_price_pence("AMZN") == 17500  # static fallback


def test_fill_uses_live_price(broker):
    fill = broker.execute_notional_buy("AMZN", 1000)  # £10 at £176/share
    assert fill.price_pence == 17600
    assert fill.quantity_micro == 56818  # 10/176 shares in micro-shares
    assert fill.broker_ref.startswith("LIVE-")
