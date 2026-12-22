import csv
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from tests.conftest import FAKE_KEY, FakeGet, FakeResponse, option, segment
from tracker import client as c
from tracker import update as u

OK = {"search_metadata": {"status": "Success"}}
NO_RESULTS = {"search_metadata": {"status": "Success"},
              "error": "Google Flights hasn't returned any results for this query."}
NOW = datetime(2026, 12, 16, 20, 43, tzinfo=u.TW)
INSIGHTS = {"lowest_price": 8800, "price_level": "typical", "typical_price_range": [8000, 12000],
            "price_history": [[1765000000, 9000]]}


def answer(prices, insights=True):
    """prices: {flight_number: price}. A made-up nonstop answer."""
    opts = [option(p, [segment("航空", n, f"2027-05-13 {10 + i:02d}:00")]) for i, (n, p) in enumerate(prices.items())]
    data = dict(OK, best_flights=opts[:1], other_flights=opts[1:])
    if insights:
        data["price_insights"] = INSIGHTS
    return data


def handler(one=None, six=None):
    one = one or (lambda: FakeResponse(200, answer({"JX 703": 9100, "IT 563": 8800})))
    six = six or (lambda: FakeResponse(200, answer({"JX 703": 54600, "IT 563": 51003})))

    def handle(p):
        return one() if p["adults"] == 1 else six()
    return handle


@pytest.fixture
def env(tmp_path):
    cfg = tmp_path / "routes.yml"
    shutil.copy(u.DEFAULT_CONFIG, cfg)
    data = tmp_path / "data"
    data.mkdir()
    return cfg, data


def set_route(cfg: Path, **changes):
    doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    doc["routes"][0].update(changes)
    cfg.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")


def go(cfg, data, h=None, now=NOW):
    get = FakeGet(h or handler())
    logs = []
    out = u.run(cfg, data, now, lambda: u.BudgetClient(api_key=FAKE_KEY, get=get), logs.append)
    return out, get, logs


def rows(data):
    with open(data / "observations.csv", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def usage(data):
    return json.loads((data / "usage.json").read_text(encoding="utf-8"))


def snapshot(data):
    return {p.name: p.read_bytes() for p in data.iterdir() if p.name != "usage.json"}


def test_config_price_basis_is_total():
    (route,) = u.load_routes(u.DEFAULT_CONFIG)
    assert route["price_basis"] == "total" and route["purchased"] is False
    assert "全部乘客的來回總價" in u.DEFAULT_CONFIG.read_text(encoding="utf-8")


def test_one_and_six_adults_per_person(env):
    cfg, data = env
    out, get, _ = go(cfg, data)
    assert out == {"result": "ok", "fetched": True, "exit": 0}
    assert len(get.calls) == 2
    got = {(r["query_id"], r["flight_number"]): r for r in rows(data)}
    assert got[("dad-202705-1p", "JX 703")]["price_per_person"] == "9100"
    assert got[("dad-202705-6p", "JX 703")]["price_raw"] == "54600"
    assert got[("dad-202705-6p", "JX 703")]["price_per_person"] == "9100"
    assert got[("dad-202705-6p", "IT 563")]["price_per_person"] == "8501"  # 8500.5 rounds half up
    assert all(r["status"] == "ok" and r["suspect"] == "false" for r in got.values())
    assert all(r["ts"] == "2026-12-16T20:43:00+08:00" for r in got.values())

    latest = json.loads((data / "latest.json").read_text(encoding="utf-8"))
    (route,) = latest["routes"]
    assert route["price_basis"] == "total" and route["price_basis_note"] == "全部乘客的來回總價"
    six = route["queries"][1]
    assert six["adults"] == 6 and six["cheapest"]["flight_number"] == "IT 563"
    assert six["cheapest_jx"]["price_per_person"] == 9100
    assert usage(data) == {"month": "2026-12", "count": 2, "limit": 230,
                           "updated_at": "2026-12-16T20:43:00+08:00"}


def test_no_nonstop_records_one_row_with_empty_price(env):
    cfg, data = env
    out, _, _ = go(cfg, data, handler(six=lambda: FakeResponse(200, NO_RESULTS)))
    assert out["exit"] == 0
    six = [r for r in rows(data) if r["query_id"] == "dad-202705-6p"]
    assert len(six) == 1
    assert six[0]["status"] == "no_nonstop"
    assert six[0]["price_raw"] == "" and six[0]["price_per_person"] == "" and six[0]["flight_number"] == ""
    latest = json.loads((data / "latest.json").read_text(encoding="utf-8"))
    q6 = latest["routes"][0]["queries"][1]
    assert q6["status"] == "no_nonstop" and q6["flights"] == [] and q6["cheapest"] is None


def test_no_nonstop_never_carries_the_old_price(env):
    cfg, data = env
    go(cfg, data)
    go(cfg, data, handler(one=lambda: FakeResponse(200, NO_RESULTS)))
    last = [r for r in rows(data) if r["query_id"] == "dad-202705-1p"][-1]
    assert last["status"] == "no_nonstop" and last["price_raw"] == ""


def test_second_query_failure_leaves_price_data_unchanged(env):
    cfg, data = env
    go(cfg, data)
    before = snapshot(data)
    out, get, logs = go(cfg, data, handler(six=lambda: FakeResponse(500, {})))
    assert out == {"result": "failed", "fetched": False, "exit": 1}
    assert snapshot(data) == before
    assert len(get.calls) == 3  # 1-adult once, 6-adult once plus one retry
    assert usage(data)["count"] == 2 + 3
    assert any("價格資料不變" in x for x in logs)


def test_first_query_failure_sends_no_second_query(env):
    cfg, data = env
    out, get, _ = go(cfg, data, handler(one=lambda: FakeResponse(200, dict(OK, error="Invalid API key"))))
    assert out["exit"] == 1 and len(get.calls) == 1
    assert not (data / "observations.csv").exists() and not (data / "latest.json").exists()
    assert usage(data)["count"] == 1


def test_unexpected_format_fails_without_writing_prices(env):
    cfg, data = env
    out, _, _ = go(cfg, data, handler(six=lambda: FakeResponse(200, {"search_metadata": {"status": "Success"}})))
    assert out["exit"] == 1 and not (data / "observations.csv").exists()


@pytest.mark.parametrize("new,expected", [
    (14000, "false"),  # +40% exactly: not more than 40%
    (14001, "true"),
    (6000, "false"),   # -40% exactly
    (5999, "true"),
])
def test_suspect_threshold_is_more_than_40_percent(env, new, expected):
    cfg, data = env
    go(cfg, data, handler(one=lambda: FakeResponse(200, answer({"JX 703": 10000}))))
    out, _, logs = go(cfg, data, handler(one=lambda: FakeResponse(200, answer({"JX 703": new}))))
    assert out["exit"] == 0
    last = [r for r in rows(data) if r["query_id"] == "dad-202705-1p"][-1]
    assert last["price_raw"] == str(new)  # recorded either way
    assert last["suspect"] == expected
    assert any("suspect" in x for x in logs) == (expected == "true")


def test_suspect_compares_same_query_and_same_flight_only(env):
    cfg, data = env
    go(cfg, data, handler(one=lambda: FakeResponse(200, answer({"JX 703": 10000}))))
    go(cfg, data, handler(one=lambda: FakeResponse(200, answer({"IT 563": 20000}))))  # new flight: no previous
    go(cfg, data, handler(one=lambda: FakeResponse(200, answer({"JX 703": 10500}))))  # vs 10000, not 20000
    assert all(r["suspect"] == "false" for r in rows(data))


def test_quota_stops_before_any_request(env):
    cfg, data = env
    (data / "usage.json").write_text(json.dumps({"month": "2026-12", "count": 227}), encoding="utf-8")
    out, get, logs = go(cfg, data)
    assert out == {"result": "quota", "fetched": False, "exit": 1}
    assert get.calls == []
    assert not (data / "observations.csv").exists()
    assert any("230" in x for x in logs)


def test_quota_allows_a_run_that_fits(env):
    cfg, data = env
    (data / "usage.json").write_text(json.dumps({"month": "2026-12", "count": 226}), encoding="utf-8")
    out, get, _ = go(cfg, data)
    assert out["exit"] == 0 and usage(data)["count"] == 228


def test_budget_client_never_exceeds_its_budget():
    get = FakeGet(lambda p: FakeResponse(503, {}))
    cl = u.BudgetClient(api_key=FAKE_KEY, get=get)
    cl.budget = 1
    with pytest.raises(Exception):
        cl.search({"adults": 1}, "q")
    assert len(get.calls) == 1  # the retry is dropped: no budget left
    with pytest.raises(u.QuotaExceeded):
        cl.search({"adults": 1}, "q")
    assert len(get.calls) == 1


def test_usage_resets_in_a_new_taiwan_month(env):
    cfg, data = env
    (data / "usage.json").write_text(json.dumps({"month": "2026-11", "count": 229}), encoding="utf-8")
    # 2026-11-30 16:30 UTC is already 2026-12-01 00:30 in Taiwan
    out, _, _ = go(cfg, data, now=datetime(2026, 11, 30, 16, 30, tzinfo=timezone.utc))
    assert out["exit"] == 0
    assert usage(data)["month"] == "2026-12" and usage(data)["count"] == 2


def test_usage_month_follows_taiwan_time_not_utc(env):
    cfg, data = env
    (data / "usage.json").write_text(json.dumps({"month": "2026-12", "count": 229}), encoding="utf-8")
    # still 2026-12-31 in UTC, but 2027-01-01 in Taiwan: a new month, so the run fits
    out, _, _ = go(cfg, data, now=datetime(2026, 12, 31, 16, 30, tzinfo=timezone.utc))
    assert out["exit"] == 0 and usage(data)["month"] == "2027-01"


def test_purchased_sends_no_request(env):
    cfg, data = env
    set_route(cfg, purchased=True)
    out, get, logs = go(cfg, data)
    assert out == {"result": "skipped", "fetched": False, "exit": 0}
    assert get.calls == [] and list(data.iterdir()) == []
    assert any("已購票" in x for x in logs)


def test_departure_day_reached_sends_no_request(env):
    cfg, data = env
    # 2027-05-12 16:10 UTC is 2027-05-13 00:10 in Taiwan: the departure day
    out, get, _ = go(cfg, data, now=datetime(2027, 5, 12, 16, 10, tzinfo=timezone.utc))
    assert out["result"] == "skipped" and out["exit"] == 0 and get.calls == []


@pytest.mark.parametrize("change, when, code", [
    ({"purchased": True}, datetime(2026, 12, 20, 14, 0, tzinfo=u.TW), "purchased"),
    ({}, datetime(2027, 5, 13, 1, 30, tzinfo=u.TW), "departed"),
])
def test_stopping_is_noted_once_in_latest_json(env, change, when, code):
    # without the note the site can only say "no update for 36 hours, the schedule may be broken"
    cfg, data = env
    go(cfg, data)
    before = snapshot(data)
    old = json.loads(before["latest.json"])
    assert "stopped" not in old["routes"][0]
    set_route(cfg, **change)
    out, get, logs = go(cfg, data, now=when)
    assert out["result"] == "skipped" and get.calls == []
    after = snapshot(data)
    new = json.loads(after["latest.json"])
    assert new["routes"][0].pop("stopped") == code
    assert new == old  # last prices and updated_at untouched
    assert {k: v for k, v in after.items() if k != "latest.json"} == {k: v for k, v in before.items() if k != "latest.json"}
    # the next runs change nothing: nothing to commit twice a day
    _, _, logs = go(cfg, data, now=when)
    assert snapshot(data) == after and not any("已註明停查" in x for x in logs)


def test_tracking_again_removes_the_stop_note(env):
    cfg, data = env
    go(cfg, data)
    set_route(cfg, purchased=True)
    go(cfg, data)
    set_route(cfg, purchased=False)
    go(cfg, data)
    assert "stopped" not in json.loads((data / "latest.json").read_text(encoding="utf-8"))["routes"][0]


@pytest.mark.parametrize("text", ["{broken", "[]", '{"routes": [1]}', '{"routes": null}'])
def test_a_broken_latest_json_does_not_fail_a_skipped_run(env, text):
    cfg, data = env
    (data / "latest.json").write_text(text, encoding="utf-8")
    set_route(cfg, purchased=True)
    out, _, logs = go(cfg, data)
    assert out == {"result": "skipped", "fetched": False, "exit": 0}
    assert (data / "latest.json").read_text(encoding="utf-8") == text
    assert any("格式不符" in x for x in logs)


def test_day_before_departure_still_queries(env):
    cfg, data = env
    out, get, _ = go(cfg, data, now=datetime(2027, 5, 12, 23, 59, tzinfo=u.TW))
    assert out["result"] == "ok" and len(get.calls) == 2


def test_missing_price_insights_is_not_a_failure(env):
    cfg, data = env
    out, _, _ = go(cfg, data, handler(six=lambda: FakeResponse(200, answer({"JX 703": 54600}, insights=False))))
    assert out["exit"] == 0
    ins = json.loads((data / "insights.json").read_text(encoding="utf-8"))
    assert ins["queries"]["dad-202705-6p"] == {"available": False}
    assert ins["queries"]["dad-202705-1p"]["available"] is True
    assert ins["queries"]["dad-202705-1p"]["price_history"] == INSIGHTS["price_history"]
    assert "Google" in ins["source"]


def test_two_runs_append_observations(env):
    cfg, data = env
    go(cfg, data)
    go(cfg, data, now=datetime(2026, 12, 17, 8, 43, tzinfo=u.TW))
    text = (data / "observations.csv").read_text(encoding="utf-8")
    assert text.count("ts,query_id") == 1  # header once
    assert text.splitlines()[0] == ",".join(u.OBS_FIELDS)
    r = rows(data)
    assert len(r) == 8
    assert {x["ts"] for x in r} == {"2026-12-16T20:43:00+08:00", "2026-12-17T08:43:00+08:00"}
    assert usage(data)["count"] == 4


def test_wrong_observations_header_fails_before_any_request(env):
    cfg, data = env
    (data / "observations.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(u.ConfigError):
        go(cfg, data)


def test_main_writes_outputs_and_never_logs_the_key(env, tmp_path, capsys):
    cfg, data = env
    out_file, summary = tmp_path / "out", tmp_path / "summary"
    code = u.main(["--config", str(cfg), "--data", str(data)],
                  env={"GITHUB_OUTPUT": str(out_file), "GITHUB_STEP_SUMMARY": str(summary)}, now=NOW)
    assert code == 1  # no SERPAPI_KEY
    assert out_file.read_text(encoding="utf-8") == "result=failed\nfetched=false\n"
    assert "SERPAPI_KEY" in summary.read_text(encoding="utf-8")


def test_main_api_error_never_prints_the_key(env, tmp_path, monkeypatch, capsys):
    cfg, data = env
    bad = {"error": f"bad key https://serpapi.com/search?api_key={FAKE_KEY}"}
    monkeypatch.setattr(c.requests, "get", FakeGet(lambda p: FakeResponse(401, bad)))
    out_file = tmp_path / "out"
    code = u.main(["--config", str(cfg), "--data", str(data)],
                  env={"SERPAPI_KEY": FAKE_KEY, "GITHUB_OUTPUT": str(out_file)}, now=NOW)
    printed = capsys.readouterr().out
    assert code == 1 and FAKE_KEY not in printed and "serpapi.com" not in printed
    assert out_file.read_text(encoding="utf-8") == "result=failed\nfetched=false\n"
    assert FAKE_KEY not in (data / "usage.json").read_text(encoding="utf-8")


def test_main_success_outputs(env, tmp_path, monkeypatch, capsys):
    cfg, data = env
    monkeypatch.setattr(c.requests, "get", FakeGet(handler()))
    out_file = tmp_path / "out"
    code = u.main(["--config", str(cfg), "--data", str(data)],
                  env={"SERPAPI_KEY": FAKE_KEY, "GITHUB_OUTPUT": str(out_file)}, now=NOW)
    assert code == 0
    assert out_file.read_text(encoding="utf-8") == "result=ok\nfetched=true\n"
    assert FAKE_KEY not in capsys.readouterr().out


def test_bad_airport_fails_and_counts_usage(env):
    cfg, data = env
    go(cfg, data)
    before = snapshot(data)
    bad = answer({"JX 703": 54600})
    bad["best_flights"][0]["flights"][0]["departure_airport"] = "TPE 2027-05-13 15:20"
    out, get, logs = go(cfg, data, handler(six=lambda: FakeResponse(200, bad)))
    assert out == {"result": "failed", "fetched": False, "exit": 1}
    assert snapshot(data) == before
    assert len(get.calls) == 2 and usage(data)["count"] == 2 + 2
    assert any("departure_airport" in x for x in logs)


def test_unexpected_exception_mid_run_counts_usage_and_hides_details(env):
    cfg, data = env
    go(cfg, data)
    before = snapshot(data)

    def six():
        raise RuntimeError(f"boom https://serpapi.com/search?api_key={FAKE_KEY}")

    out, get, logs = go(cfg, data, handler(six=six))
    assert out == {"result": "failed", "fetched": False, "exit": 1}
    assert snapshot(data) == before
    assert len(get.calls) == 2 and usage(data)["count"] == 2 + 2
    text = "\n".join(logs)
    assert "RuntimeError" in text
    assert FAKE_KEY not in text and "serpapi.com" not in text and "boom" not in text
    assert FAKE_KEY not in (data / "usage.json").read_text(encoding="utf-8")


def test_unexpected_exception_in_parse_counts_usage(env, monkeypatch):
    cfg, data = env

    def broken(*a, **k):
        raise KeyError(FAKE_KEY)

    monkeypatch.setattr(u, "parse", broken)
    out, get, logs = go(cfg, data)
    assert out["exit"] == 1 and len(get.calls) == 1 and usage(data)["count"] == 1
    assert not (data / "observations.csv").exists()
    assert FAKE_KEY not in "\n".join(logs) and any("KeyError" in x for x in logs)


def test_main_unexpected_exception_logs_type_only(env, tmp_path, monkeypatch, capsys):
    cfg, data = env

    def broken(*a, **k):
        raise RuntimeError(f"secret {FAKE_KEY}")

    monkeypatch.setattr(u, "run", broken)
    out_file = tmp_path / "out"
    code = u.main(["--config", str(cfg), "--data", str(data)],
                  env={"SERPAPI_KEY": FAKE_KEY, "GITHUB_OUTPUT": str(out_file)}, now=NOW)
    printed = capsys.readouterr().out
    assert code == 1 and "RuntimeError" in printed and FAKE_KEY not in printed
    assert out_file.read_text(encoding="utf-8") == "result=failed\nfetched=false\n"
