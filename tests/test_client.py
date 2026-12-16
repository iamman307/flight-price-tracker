import traceback

import pytest
import requests

from tests.conftest import FAKE_KEY, FakeGet, FakeResponse, NetworkBlocked
from tracker import client as c

ROUTE = {
    "departure_id": "TPE",
    "arrival_id": "DAD",
    "outbound_date": "2027-05-13",
    "return_date": "2027-05-18",
    "nonstop": True,
    "currency": "TWD",
    "hl": "zh-TW",
    "gl": "tw",
}
LEAK_URL = f"https://serpapi.com/search?engine=google_flights&api_key={FAKE_KEY}"


def make(handler, **kw):
    get = FakeGet(handler)
    return c.SerpApiClient(api_key=FAKE_KEY, get=get, **kw), get


def assert_clean(text):
    assert FAKE_KEY not in text
    assert "api_key" not in text
    assert "://" not in text
    assert "serpapi.com" not in text


def test_params_follow_plan_section_1():
    assert c.round_trip_params(ROUTE, 6) == {
        "engine": "google_flights",
        "departure_id": "TPE",
        "arrival_id": "DAD",
        "outbound_date": "2027-05-13",
        "return_date": "2027-05-18",
        "type": 1,
        "stops": 1,
        "adults": 6,
        "currency": "TWD",
        "hl": "zh-TW",
        "gl": "tw",
    }


def test_normal_search():
    payload = {"search_metadata": {"status": "Success"}, "best_flights": []}
    cl, get = make(lambda p: FakeResponse(200, payload))
    assert cl.search(c.round_trip_params(ROUTE, 1), label="q") == payload
    assert cl.requests_made == 1
    (call,) = get.calls
    assert call["timeout"] == 60
    assert call["params"]["api_key"] == FAKE_KEY
    assert call["params"]["adults"] == 1


def test_defaults():
    cl = c.SerpApiClient(api_key=FAKE_KEY)
    assert cl.timeout == 60 and cl.retries == 1
    assert FAKE_KEY not in repr(cl)


def test_key_only_from_env():
    assert c.SerpApiClient.from_env({"SERPAPI_KEY": FAKE_KEY}).api_key == FAKE_KEY
    with pytest.raises(c.MissingKeyError, match="SERPAPI_KEY"):
        c.SerpApiClient.from_env({})
    with pytest.raises(ValueError):
        cl, _ = make(lambda p: FakeResponse(200, {}))
        cl.search({"api_key": "x"})


def test_api_error_fails_without_retry_and_hides_key():
    payload = {"error": f"Invalid API key {FAKE_KEY}, see {LEAK_URL}"}
    cl, get = make(lambda p: FakeResponse(200, payload))
    with pytest.raises(c.APIError) as ei:
        cl.search({"engine": "google_flights"}, label="dad-202705-1p")
    assert "dad-202705-1p" in str(ei.value)
    assert_clean(str(ei.value))
    assert cl.requests_made == 1 and len(get.calls) == 1


def test_http_401_is_api_error():
    cl, _ = make(lambda p: FakeResponse(401, {"error": "Invalid API key. " + LEAK_URL}))
    with pytest.raises(c.APIError, match="HTTP 401") as ei:
        cl.search({}, label="q")
    assert_clean(str(ei.value))
    assert cl.requests_made == 1


def test_status_error_and_bad_json():
    cl, _ = make(lambda p: FakeResponse(200, {"search_metadata": {"status": "Error"}}))
    with pytest.raises(c.APIError, match="status"):
        cl.search({}, label="q")
    cl, _ = make(lambda p: FakeResponse(200, text="<html>"))
    with pytest.raises(c.APIError, match="JSON"):
        cl.search({}, label="q")
    cl, _ = make(lambda p: FakeResponse(200, ["not", "a", "dict"]))
    with pytest.raises(c.APIError, match="JSON"):
        cl.search({}, label="q")


def test_timeout_retries_once_by_default_and_hides_key():
    def boom(p):
        raise requests.Timeout(f"HTTPSConnectionPool: Read timed out. url: {LEAK_URL}")

    cl, get = make(boom)
    with pytest.raises(c.RequestFailed) as ei:
        cl.search({}, label="dad-202705-6p")
    msg = str(ei.value)
    assert "逾時" in msg and "60" in msg and "2 次" in msg
    assert_clean(msg)
    assert cl.requests_made == 2 and len(get.calls) == 2
    # the original exception (which carries the URL) is not chained into the traceback
    assert ei.value.__cause__ is None and ei.value.__context__ is None
    tb = "".join(traceback.format_exception(ei.value))
    assert_clean(tb)


def test_connection_error_hides_key():
    def boom(p):
        raise requests.ConnectionError(f"Max retries exceeded with url: {LEAK_URL}")

    cl, _ = make(boom, retries=0)
    with pytest.raises(c.RequestFailed) as ei:
        cl.search({}, label="q")
    assert_clean("".join(traceback.format_exception(ei.value)))
    assert cl.requests_made == 1


def test_retries_are_configurable():
    seq = iter([FakeResponse(502, {}), FakeResponse(503, {}), FakeResponse(200, {"best_flights": []})])
    cl, _ = make(lambda p: next(seq), retries=2)
    assert cl.search({}, label="q") == {"best_flights": []}
    assert cl.requests_made == 3

    cl, _ = make(lambda p: FakeResponse(500, {}), retries=0)
    with pytest.raises(c.RequestFailed, match="HTTP 500"):
        cl.search({}, label="q")
    assert cl.requests_made == 1

    with pytest.raises(ValueError):
        c.SerpApiClient(api_key=FAKE_KEY, retries=-1)


def test_sanitize():
    assert c.sanitize(f"a {LEAK_URL} b", (FAKE_KEY,)) == "a <url> b"
    assert c.sanitize(f"key={FAKE_KEY}", (FAKE_KEY,)) == "key=<redacted>"


def test_network_is_blocked_in_tests():
    with pytest.raises(NetworkBlocked):
        requests.get("https://example.invalid/", timeout=1)


NO_RESULTS_TEXT = "Google Flights hasn't returned any results for this query."


def test_no_results_answer_is_returned_not_raised():
    payload = {"search_metadata": {"status": "Success"}, "error": NO_RESULTS_TEXT}
    cl, get = make(lambda p: FakeResponse(200, payload))
    assert cl.search({}, label="q") == payload
    assert c.is_no_results(payload)
    assert cl.requests_made == 1 and len(get.calls) == 1


@pytest.mark.parametrize("status_code,payload", [
    (200, {"search_metadata": {"status": "Success"}, "error": "Some other problem."}),
    (200, {"search_metadata": {"status": "Error"}, "error": NO_RESULTS_TEXT}),
    (200, {"error": NO_RESULTS_TEXT}),  # no status at all
    (400, {"search_metadata": {"status": "Success"}, "error": NO_RESULTS_TEXT}),
])
def test_only_the_exact_no_results_case_is_accepted(status_code, payload):
    cl, _ = make(lambda p: FakeResponse(status_code, payload))
    with pytest.raises(c.APIError):
        cl.search({}, label="q")
    assert cl.requests_made == 1
