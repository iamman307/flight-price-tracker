import pytest
import requests

from tests.conftest import FAKE_KEY, FakeGet, FakeResponse, option, segment
from tracker import client as c
from tracker import probe

ROUTE = probe.load_route(probe.DEFAULT_CONFIG)
TOKEN_CHEAP = "tok-cheap-made-up"
TOKEN_DEAR = "tok-dear-made-up"
OK = {"search_metadata": {"status": "Success"}}
# made-up text in the shape of SerpApi's "no results" answer
NO_RESULTS = {"search_metadata": {"status": "Success"},
              "error": "Google Flights hasn't returned any results for this query."}


def outbound_1p():
    return dict(
        OK,
        best_flights=[option(9100, [segment("星宇航空", "JX 703", "2027-05-13 15:20")], TOKEN_DEAR)],
        other_flights=[option(8800, [segment("越捷航空", "VJ 943", "2027-05-13 07:10")], TOKEN_CHEAP)],
        price_insights={"lowest_price": 8800, "price_level": "typical", "typical_price_range": [8000, 12000]},
    )


def outbound_6p():
    return dict(
        OK,
        best_flights=[option(54600, [segment("星宇航空", "JX 703", "2027-05-13 15:20")], "tok-6p")],
        price_insights={"price_level": "high", "typical_price_range": [48000, 70000]},
    )


def return_legs():
    return dict(OK, best_flights=[option(8800, [segment("越捷航空", "VJ 942", "2027-05-18 11:30")])])


def router(one=outbound_1p, six=outbound_6p, ret=return_legs):
    def handle(p):
        if "departure_token" in p:
            return FakeResponse(200, ret())
        return FakeResponse(200, one() if p["adults"] == 1 else six())
    return handle


def run_with(handler):
    get = FakeGet(handler)
    cl = probe._Capped(api_key=FAKE_KEY, retries=0, get=get)
    lines, code = probe.run(ROUTE, cl)
    return "\n".join(lines), code, get


def test_config_matches_plan():
    assert ROUTE["id"] == "dad-202705"
    assert (ROUTE["departure_id"], ROUTE["arrival_id"]) == ("TPE", "DAD")
    assert (ROUTE["outbound_date"], ROUTE["return_date"]) == ("2027-05-13", "2027-05-18")
    assert ROUTE["nonstop"] is True
    assert (ROUTE["currency"], ROUTE["hl"], ROUTE["gl"]) == ("TWD", "zh-TW", "tw")
    assert ROUTE["price_basis"] == "total"  # V1, V2 confirmed 2026-12-16
    assert ROUTE["target_price"] is None
    assert ROUTE["purchased"] is False
    assert [(q["query_id"], q["adults"]) for q in ROUTE["queries"]] == [
        ("dad-202705-1p", 1), ("dad-202705-6p", 6)]


def test_normal_run_makes_three_requests():
    text, code, get = run_with(router())
    assert code == 0
    assert len(get.calls) == 3
    adults = [call["params"]["adults"] for call in get.calls]
    assert adults == [1, 6, 1]
    # return query uses the token of the cheapest 1-adult flight (other_flights, 8800)
    assert get.calls[2]["params"]["departure_token"] == TOKEN_CHEAP
    assert get.calls[2]["params"]["stops"] == 1 and get.calls[2]["params"]["type"] == 1
    assert "| dad-202705-1p | 星宇航空 | JX 703 | 2027-05-13 15:20 | 1 | 9100 |" in text
    assert "| dad-202705-1p | 越捷航空 | VJ 943 | 2027-05-13 07:10 | 1 | 8800 |" in text
    assert "| dad-202705-6p | 星宇航空 | JX 703 | 2027-05-13 15:20 | 1 | 54600 |" in text
    assert "| 航空 | 航班 | 出發時間 | 回程航段數 | price 原始值 |" in text
    assert "| 越捷航空 | VJ 942 | 2027-05-18 11:30 | 1 | 8800 |" in text
    assert "| dad-202705-1p | typical | [8000, 12000] |" in text
    assert "| dad-202705-6p | high | [48000, 70000] |" in text
    assert "實際請求次數：3" in text
    assert "錯誤" not in text
    for secret in (FAKE_KEY, TOKEN_CHEAP, TOKEN_DEAR, "tok-6p", "api_key", "://"):
        assert secret not in text
    # no wording that interprets the price
    for word in ("單程", "總價", "每人價"):
        assert word not in text


def test_multi_segment_row():
    def one():
        segs = [segment("星宇航空", "JX 1", "2027-05-13 08:00"), segment("星宇航空", "JX 2", "2027-05-13 12:00")]
        return dict(OK, best_flights=[option(9999, segs, TOKEN_CHEAP)])
    text, code, _ = run_with(router(one=one))
    assert code == 0
    assert "| dad-202705-1p | 星宇航空 | JX 1 / JX 2 | 2027-05-13 08:00 | 2 | 9999 |" in text


def test_no_nonstop_is_not_an_error():
    text, code, get = run_with(router(one=lambda: dict(OK), six=lambda: dict(OK, best_flights=[], other_flights=[])))
    assert code == 0
    assert len(get.calls) == 2  # no return query without a token
    assert "| dad-202705-1p | 查無直飛 | | | | |" in text
    assert "| dad-202705-6p | 查無直飛 | | | | |" in text
    assert "沒有 departure_token" in text and "未查回程" in text
    assert "| dad-202705-1p | （無） | （無） |" in text
    assert "實際請求次數：2" in text


def test_cheapest_without_token():
    def one():
        return dict(OK, best_flights=[option(7000, [segment("星宇航空", "JX 703", "2027-05-13 15:20")])])
    text, code, get = run_with(router(one=one))
    assert code == 0 and len(get.calls) == 2
    assert "JX 703）沒有 departure_token，未查回程" in text


def test_no_priced_flight():
    def one():
        return dict(OK, best_flights=[option(None, [segment("星宇航空", "JX 703", "2027-05-13 15:20")], TOKEN_CHEAP)])
    text, code, get = run_with(router(one=one))
    assert code == 0 and len(get.calls) == 2
    assert "沒有可比較的 price" in text


def test_return_has_no_nonstop():
    text, code, get = run_with(router(ret=lambda: dict(OK)))
    assert code == 0 and len(get.calls) == 3
    assert "回程查無直飛" in text


def test_api_error_fails_the_run_and_hides_key():
    def handle(p):
        if p["adults"] == 6:
            return FakeResponse(200, {"error": f"Invalid API key {FAKE_KEY} https://serpapi.com/x?api_key={FAKE_KEY}"})
        return FakeResponse(200, outbound_1p())
    text, code, get = run_with(handle)
    assert code == 1
    assert len(get.calls) == 2  # stops at the error, no return query
    assert "### 錯誤" in text and "dad-202705-6p" in text
    assert "實際請求次數：2" in text
    for secret in (FAKE_KEY, "api_key", "://", "serpapi.com"):
        assert secret not in text


def test_timeout_fails_without_retry():
    def boom(p):
        raise requests.Timeout(f"timed out https://serpapi.com/search?api_key={FAKE_KEY}")
    text, code, get = run_with(boom)
    assert code == 1
    assert len(get.calls) == 1  # probe never retries
    assert "逾時" in text and "實際請求次數：1" in text
    assert FAKE_KEY not in text and "://" not in text


def test_bad_format_fails():
    text, code, _ = run_with(router(one=lambda: dict(OK, best_flights={"oops": 1})))
    assert code == 1 and "格式不符" in text


def test_request_cap():
    cl = probe._Capped(api_key=FAKE_KEY, retries=0, get=FakeGet(lambda p: FakeResponse(200, dict(OK))))
    for _ in range(probe.MAX_REQUESTS):
        cl.search({}, label="q")
    with pytest.raises(c.FlightsError, match="上限"):
        cl.search({}, label="q")
    assert cl.requests_made == probe.MAX_REQUESTS


def test_main_writes_step_summary(tmp_path, monkeypatch):
    get = FakeGet(router())
    monkeypatch.setattr(c.requests, "get", get)
    summary = tmp_path / "summary.md"
    env = {"SERPAPI_KEY": FAKE_KEY, "GITHUB_STEP_SUMMARY": str(summary)}
    assert probe.main([], env=env) == 0
    text = summary.read_text(encoding="utf-8")
    assert "### 去程航班" in text and "實際請求次數：3" in text
    assert FAKE_KEY not in text
    assert all(call["timeout"] == 60 for call in get.calls)


def test_main_without_key(tmp_path, monkeypatch):
    get = FakeGet(router())
    monkeypatch.setattr(c.requests, "get", get)
    summary = tmp_path / "summary.md"
    assert probe.main([], env={"GITHUB_STEP_SUMMARY": str(summary)}) == 1
    assert "請先設定環境變數 SERPAPI_KEY" in summary.read_text(encoding="utf-8")
    assert get.calls == []


def test_main_api_error_exit_code(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(c.requests, "get", FakeGet(lambda p: FakeResponse(200, {"error": "boom"})))
    assert probe.main([], env={"SERPAPI_KEY": FAKE_KEY}) == 1
    assert "boom" in capsys.readouterr().out


def test_bad_config(tmp_path):
    p = tmp_path / "routes.yml"
    p.write_text("routes:\n  - id: x\n    queries:\n      - {query_id: a, adults: 1}\n", encoding="utf-8")
    with pytest.raises(probe.ConfigError):
        probe.load_route(p)
    p.write_text("routes: []\n", encoding="utf-8")
    with pytest.raises(probe.ConfigError):
        probe.load_route(p)


def test_return_price_is_listed_raw():
    def ret():
        return dict(OK, best_flights=[option(12345, [segment("越捷航空", "VJ 942", "2027-05-18 11:30")]),
                                      option(None, [segment("星宇航空", "JX 704", "2027-05-18 18:00")])])
    text, code, _ = run_with(router(ret=ret))
    assert code == 0
    assert "| 越捷航空 | VJ 942 | 2027-05-18 11:30 | 1 | 12345 |" in text
    assert "| 星宇航空 | JX 704 | 2027-05-18 18:00 | 1 | （無） |" in text


def test_1p_no_results_is_no_nonstop_and_continues():
    text, code, get = run_with(router(one=lambda: dict(NO_RESULTS)))
    assert code == 0
    assert [call["params"]["adults"] for call in get.calls] == [1, 6]  # 6p still runs, no return query
    assert "| dad-202705-1p | 查無直飛（API 回應查無結果） | | | | |" in text
    assert "| dad-202705-6p | 星宇航空 | JX 703 | 2027-05-13 15:20 | 1 | 54600 |" in text
    assert "沒有 departure_token" in text
    assert "錯誤" not in text and "實際請求次數：2" in text


def test_6p_no_results_is_no_nonstop_and_continues():
    text, code, get = run_with(router(six=lambda: dict(NO_RESULTS)))
    assert code == 0
    assert len(get.calls) == 3  # return query still runs
    assert "| dad-202705-6p | 查無直飛（API 回應查無結果） | | | | |" in text
    assert "| 越捷航空 | VJ 942 | 2027-05-18 11:30 | 1 | 8800 |" in text
    assert "錯誤" not in text


def test_return_no_results_is_not_an_error():
    text, code, get = run_with(router(ret=lambda: dict(NO_RESULTS)))
    assert code == 0 and len(get.calls) == 3
    assert "回程查無直飛（API 回應查無結果）。" in text
    assert "錯誤" not in text


@pytest.mark.parametrize("which", ["one", "six", "ret"])
def test_success_status_with_other_error_still_fails(which):
    bad = lambda: {"search_metadata": {"status": "Success"}, "error": "Some other problem."}
    text, code, _ = run_with(router(**{which: bad}))
    assert code == 1
    assert "### 錯誤" in text and "Some other problem." in text
