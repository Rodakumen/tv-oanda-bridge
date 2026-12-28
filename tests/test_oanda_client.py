import json
import httpx
import pytest

from oanda.oanda_client import OandaClient


def make_client(handler):
    return OandaClient(
        token="test-token",
        account_id="acc-1",
        transport=httpx.MockTransport(handler),
    )


def test_place_order_sends_expected_request():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"orderFillTransaction": {"id": "5"}})

    client = make_client(handler)
    result = client.place_order("EUR_USD", -500)

    request = seen[0]
    body = json.loads(request.content)
    assert request.method == "POST"
    assert request.url.path == "/v3/accounts/acc-1/orders"
    assert request.headers["Authorization"] == "Bearer test-token"
    assert body["order"]["units"] == "-500"
    assert result == {"orderFillTransaction": {"id": "5"}}

def test_place_order_raises_on_error_status():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"errorMessage": "bad"})

    client = make_client(handler)

    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        client.place_order("EUR_USD", -500)

    assert exc_info.value.response.status_code == 400

def test_close_position_with_no_position_sends_no_close():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"position": {"instrument": "EUR_USD", "long": {"units": "0"}, "short": {"units": "0"}}})

    client = make_client(handler)
    result = client.close_position("EUR_USD")

    assert result == {"status": "no_position"}
    assert [r.method for r in seen] == ["GET"]


def test_close_position_closes_open_long():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"position": {
                "instrument": "EUR_USD",
                "long": {"units": "10"},
                "short": {"units": "0"},
            }})
        return httpx.Response(200, json={"longOrderFillTransaction": {"id": "7"}})

    client = make_client(handler)
    result = client.close_position("EUR_USD")

    assert [r.method for r in seen] == ["GET", "PUT"]
    close_request = seen[1]
    assert close_request.url.path == "/v3/accounts/acc-1/positions/EUR_USD/close"
    assert json.loads(close_request.content) == {"longUnits": "ALL"}
    assert result == {"longOrderFillTransaction": {"id": "7"}}

def test_close_position_raises_when_close_is_rejected():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"position": {
                "instrument": "EUR_USD",
                "long": {"units": "10"},
                "short": {"units": "0"},
            }})
        return httpx.Response(400, json={"errorMessage": "bad"})

    client = make_client(handler)

    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        client.close_position("EUR_USD")

    assert exc_info.value.response.status_code == 400

def test_close_position_raises_when_position_lookup_fails():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(500, json={"errorMessage": "server error"})

    client = make_client(handler)

    with pytest.raises(httpx.HTTPStatusError):
        client.close_position("EUR_USD")

    assert [r.method for r in seen] == ["GET"]