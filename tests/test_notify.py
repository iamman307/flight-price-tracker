"""tracker/notify.py: ntfy price-drop and fetch-health alerts (T012 rules 2-8).

All data here is made up. The ntfy server is a fake session: nothing reaches the network.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tracker import notify
from tracker.update import OBS_FIELDS

TW = timezone(timedelta(hours=8))
T0 = datetime(2027, 1, 1, 8, 43, tzinfo=TW)
TOPIC = "made-up-topic-zz9x"          # not a real topic
SERVER = "https://push.example.test"   # not a real server
Q1, Q6 = "test-1p", "test-6p"

CONFIG = """
routes:
  - id: test-route
    departure_id: TPE
    arrival_id: DAD
    outbound_date: "2027-05-13"
    return_date: "2027-05-18"
    nonstop: true
    currency: TWD
    hl: zh-TW
    gl: tw
    price_basis: {basis}
    target_price: {target}
    purchased: {purchased}
    queries:
      - query_id: test-1p
        adults: 1
      - query_id: test-6p
        adults: 6
"""


class FakeResp:
    def __init__(self, status=200, text="ok"):
        self.status_code = status
        self.text = text


class FakeSession:
    """Stands in for requests.Session: records each publish, answers with `status` or raises `exc`."""

    def __init__(self, status=200, exc=None, text="ok"):
        self.status, self.exc, self.text = status, exc, text
        self.posts = []

    def post(self, url, json=None, timeout=None, headers=None):
        self.posts.append({"url": url, "json": json, "timeout": timeout, "headers": headers})
        if self.exc:
            raise self.exc
        return FakeResp(self.status, self.text)


class Env:
    """A repo-like temp folder: config/routes.yml and data/observations.csv."""

    def __init__(self, tmp: Path, basis="total", target="", purchased="false"):
        tmp.mkdir(parents=True, exist_ok=True)
        self.cfg = tmp / "routes.yml"
        self.cfg.write_text(CONFIG.format(basis=basis, target=target, purchased=purchased), encoding="utf-8")
        self.data = tmp / "data"
        self.data.mkdir()
        self.rows: list[dict] = []

    def add(self, day: float, qid=Q6, flights=(), no_nonstop=False):
        """flights: [(flight_number, per_person, suspect)]; prices are per person, adults 6 for Q6."""
        ts = (T0 + timedelta(days=day)).isoformat(timespec="seconds")
        adults = 6 if qid == Q6 else 1
        if no_nonstop:
            self.rows.append(dict({k: "" for k in OBS_FIELDS}, ts=ts, query_id=qid, status="no_nonstop",
                                  suspect="false"))
        for fn, pp, sus in flights:
            airline = "星宇航空" if fn.startswith("JX") else "測試航空"
            self.rows.append({"ts": ts, "query_id": qid, "airline": airline, "flight_number": fn,
                              "depart_at": "2027-05-13 09:00", "arrive_at": "2027-05-13 11:00",
                              "price_raw": str(pp * adults), "price_per_person": str(pp), "status": "ok",
                              "suspect": "true" if sus else "false"})
        self.write()
        return T0 + timedelta(days=day)

    def write(self):
        with open(self.data / "observations.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=OBS_FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(self.rows)

    def run(self, now, fetch="ok", session=None, topic=TOPIC, server=SERVER, repo="someone/flight-price-tracker"):
        session = session or FakeSession()
        logs: list[str] = []
        env = {"GITHUB_REPOSITORY": repo}
        ntfy = notify.Ntfy(session, topic, server, logs.append)
        out = notify.run(self.cfg, self.data, fetch, now, ntfy, env, logs.append)
        return out, session, logs

    def state(self):
        p = self.data / notify.STATE_FILE
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def flat(e: Env, days: int, price=10000, jx=12000):
    """Two flights a day for `days` days (day 0 .. days-1), no change."""
    for d in range(days):
        e.add(d, flights=[("IT 1", price, False), ("JX 703", jx, False)])


def rules_of(out):
    return sorted(c.rule for c in out["candidates"])


# -- rule 3a: new low ------------------------------------------------------------------

def test_new_low_waits_for_seven_days(env):
    flat(env, 3)
    now = env.add(3, flights=[("IT 1", 9000, False)])  # 10% lower, but only 3 days tracked
    out, s, _ = env.run(now)
    assert out["candidates"] == [] and s.posts == []


def test_new_low_after_seven_days_alerts(env):
    flat(env, 7)
    now = env.add(7, flights=[("IT 1", 9700, False), ("JX 703", 12000, False)])  # exactly 3% lower
    out, s, _ = env.run(now)
    assert rules_of(out) == ["new_low"]
    assert len(s.posts) == 1


def test_new_low_needs_three_percent(env):
    flat(env, 7)
    now = env.add(7, flights=[("IT 1", 9701, False), ("JX 703", 12000, False)])  # 2.99%
    out, s, _ = env.run(now)
    assert out["candidates"] == [] and s.posts == []


def test_rules_use_the_six_person_query_only(env):
    for d in range(8):
        env.add(d, qid=Q1, flights=[("IT 1", 10000 if d < 7 else 5000, False)])
        env.add(d, flights=[("IT 1", 10000, False)])
    out, s, _ = env.run(T0 + timedelta(days=7))
    assert out["candidates"] == [] and s.posts == []


def test_seven_days_count_from_the_first_record_even_without_nonstop(env):
    env.add(0, no_nonstop=True)
    for d in range(1, 7):
        env.add(d, flights=[("IT 1", 10000, False)])
    now = env.add(7, flights=[("IT 1", 9000, False)])
    assert rules_of(env.run(now)[0]) == ["new_low"]


# -- rule 3b: 星宇 against the 7-day median ----------------------------------------------

def test_jx_drop_against_the_seven_day_median(env):
    flat(env, 8, jx=12000)
    now = env.add(8, flights=[("IT 1", 10000, False), ("JX 703", 11400, False)])  # exactly 5% lower
    out, _, _ = env.run(now)
    assert rules_of(out) == ["jx_drop"]
    (c,) = out["candidates"]
    assert c.reference == 12000 and c.percent == 5.0


def test_jx_drop_needs_five_percent(env):
    flat(env, 8, jx=12000)
    now = env.add(8, flights=[("IT 1", 10000, False), ("JX 703", 11401, False)])
    assert env.run(now)[0]["candidates"] == []


def test_jx_median_uses_only_the_last_seven_days(env):
    for d in range(4):
        env.add(d, flights=[("IT 1", 10000, False), ("JX 703", 20000, False)])  # old, high: outside the window
    for d in range(4, 10):
        env.add(d, flights=[("IT 1", 10000, False), ("JX 703", 12000, False)])
    now = env.add(10, flights=[("IT 1", 10000, False), ("JX 703", 11500, False)])  # only 4.2% under 12000
    assert env.run(now)[0]["candidates"] == []


def test_jx_drop_waits_for_seven_days(env):
    flat(env, 3, jx=12000)
    now = env.add(3, flights=[("IT 1", 10000, False), ("JX 703", 9000, False)])
    assert env.run(now)[0]["candidates"] == []


def test_no_jx_this_time_no_jx_alert(env):
    flat(env, 8)
    now = env.add(8, flights=[("IT 1", 10000, False)])
    assert env.run(now)[0]["candidates"] == []


# -- rule 3c: target price --------------------------------------------------------------

def test_target_alerts_without_waiting(tmp_path):
    e = Env(tmp_path, target="9500")
    e.add(0, flights=[("IT 1", 10000, False)])
    now = e.add(1, flights=[("IT 1", 9500, False)])  # equal to the target
    out, _, _ = e.run(now)
    assert rules_of(out) == ["target"]


def test_target_above_does_not_alert_and_empty_target_is_skipped(tmp_path):
    e = Env(tmp_path, target="9000")
    now = e.add(0, flights=[("IT 1", 9001, False)])
    assert e.run(now)[0]["candidates"] == []
    e2 = Env(tmp_path / "b", target="")  # empty: rule not checked
    now = e2.add(0, flights=[("IT 1", 1, False)])
    assert e2.run(now)[0]["candidates"] == []


def test_target_must_be_a_positive_whole_number(tmp_path):
    e = Env(tmp_path, target='"abc"')
    now = e.add(0, flights=[("IT 1", 1000, False)])
    out, _, logs = e.run(now)
    assert out["candidates"] == []
    assert any("target_price 不是正整數" in x for x in logs)


# -- rule 4: suspect --------------------------------------------------------------------

def test_suspect_point_is_not_alerted_but_the_next_run_is(tmp_path):
    e = Env(tmp_path, target="9000")
    flat(e, 7)
    now = e.add(7, flights=[("IT 1", 5000, True), ("JX 703", 12000, False)])
    out, s, logs = e.run(now)
    assert out["candidates"] == [] and s.posts == []
    assert any("suspect" in x for x in logs)
    # the price holds: the next point is not suspect and the suspect one is left out of the history
    now = e.add(7.5, flights=[("IT 1", 5000, False), ("JX 703", 12000, False)])
    out, s, _ = e.run(now)
    assert rules_of(out) == ["new_low", "target"]
    (c,) = [c for c in out["candidates"] if c.rule == "new_low"]
    assert c.reference == 10000  # previous lowest without the suspect 5000


def test_suspect_jx_point_is_not_alerted(env):
    flat(env, 8, jx=12000)
    now = env.add(8, flights=[("IT 1", 10000, False), ("JX 703", 6000, True)])
    assert env.run(now)[0]["candidates"] == []


def test_suspect_points_are_left_out_of_the_median(env):
    flat(env, 4, jx=12000)
    for d in range(4, 8):
        env.add(d, flights=[("IT 1", 10000, False), ("JX 703", 30000, True)])  # would lift the median
    now = env.add(8, flights=[("IT 1", 10000, False), ("JX 703", 11400, False)])
    (c,) = env.run(now)[0]["candidates"]
    assert c.rule == "jx_drop" and c.reference == 12000


# -- rule 5: no repeat, re-arm, failed sends ----------------------------------------------

def test_target_alerts_again_only_three_percent_below_the_price_sent(tmp_path):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9400, False)])
    assert rules_of(e.run(now)[0]) == ["target"]
    now = e.add(0.5, flights=[("IT 1", 9400, False)])
    out, s, _ = e.run(now)
    assert out["candidates"] == [] and s.posts == []
    now = e.add(1, flights=[("IT 1", 9119, False)])  # 2.99% below 9400: not yet
    out, s, _ = e.run(now)
    assert out["candidates"] == [] and s.posts == []
    now = e.add(1.5, flights=[("IT 1", 9118, False)])  # exactly 3% below 9400
    assert rules_of(e.run(now)[0]) == ["target"]
    assert e.state()["rules"]["test-6p:target"]["notified_price"] == 9118


def test_jx_alerts_again_only_three_percent_below_the_price_sent(env):
    flat(env, 8, jx=12000)
    now = env.add(8, flights=[("IT 1", 10000, False), ("JX 703", 11000, False)])
    assert rules_of(env.run(now)[0]) == ["jx_drop"]
    now = env.add(8.5, flights=[("IT 1", 10000, False), ("JX 703", 10671, False)])  # 2.99% below 11000
    assert env.run(now)[0]["candidates"] == []
    now = env.add(9, flights=[("IT 1", 10000, False), ("JX 703", 10670, False)])  # exactly 3% below
    out, _, _ = env.run(now)
    assert rules_of(out) == ["jx_drop"]
    assert env.state()["rules"]["test-6p:jx_drop"]["notified_price"] == 10670


def test_back_over_the_threshold_re_arms(tmp_path):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9400, False)])
    assert rules_of(e.run(now)[0]) == ["target"]
    now = e.add(1, flights=[("IT 1", 9600, False)])  # back over the target
    out, _, logs = e.run(now)
    assert out["candidates"] == [] and any("回到門檻以上" in x for x in logs)
    assert "test-6p:target" not in e.state()["rules"]
    now = e.add(2, flights=[("IT 1", 9450, False)])  # higher than the first alert, but re-armed
    assert rules_of(e.run(now)[0]) == ["target"]


def test_no_nonstop_or_suspect_does_not_re_arm(tmp_path):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9400, False)])
    e.run(now)
    now = e.add(1, no_nonstop=True)
    e.run(now)
    now = e.add(2, flights=[("IT 1", 20000, True)])
    e.run(now)
    assert e.state()["rules"]["test-6p:target"]["notified_price"] == 9400
    now = e.add(3, flights=[("IT 1", 9400, False)])
    assert e.run(now)[0]["candidates"] == []


def test_failed_send_is_not_counted_and_is_sent_next_run(tmp_path):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9400, False)])
    out, s, logs = e.run(now, session=FakeSession(status=500))
    assert len(s.posts) == 1 and not out["sent"]
    assert e.state() is None or "test-6p:target" not in e.state()["rules"]
    # next run fetched nothing new (fetch failed): the same point is sent now
    out, s, _ = e.run(now + timedelta(hours=12), fetch="failed")
    assert out["sent"] and rules_of(out) == ["target"]
    # and not again after that
    out, s, _ = e.run(now + timedelta(hours=24), fetch="failed")
    assert out["candidates"] == []


def test_failed_send_is_dropped_when_the_price_no_longer_holds(tmp_path):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9400, False)])
    e.run(now, session=FakeSession(exc=ConnectionError("x")))
    now = e.add(1, flights=[("IT 1", 9800, False)])
    out, s, _ = e.run(now)
    assert out["candidates"] == [] and s.posts == []


def test_new_low_does_not_repeat_on_the_same_point(env):
    flat(env, 7)
    now = env.add(7, flights=[("IT 1", 9000, False), ("JX 703", 12000, False)])
    assert rules_of(env.run(now)[0]) == ["new_low"]
    out, s, _ = env.run(now + timedelta(hours=12), fetch="failed")  # same data again
    assert out["candidates"] == [] and s.posts == []


# -- rule 6: fetch health -------------------------------------------------------------------

def test_two_failures_alert_once_then_recovery_once(env):
    out, s, _ = env.run(T0, fetch="failed")
    assert out["broken"] is None and s.posts == []
    out, s, _ = env.run(T0, fetch="quota")  # quota counts as a failure
    assert out["broken"] == 2 and len(s.posts) == 1
    assert "抓取中斷" in s.posts[0]["json"]["title"]
    out, s, _ = env.run(T0, fetch="failed")
    assert out["broken"] is None and s.posts == []
    out, s, _ = env.run(T0, fetch="ok")
    assert out["recovered"] and "抓取恢復" in s.posts[0]["json"]["title"]
    out, s, _ = env.run(T0, fetch="ok")
    assert not out["recovered"] and s.posts == []
    assert env.state()["fetch"] == {"consecutive_failures": 0, "broken_notified": False}


def test_skipped_runs_are_not_failures(env):
    env.run(T0, fetch="failed")
    env.run(T0, fetch="skipped")
    assert env.state()["fetch"]["consecutive_failures"] == 1
    out, s, _ = env.run(T0, fetch="failed")
    assert out["broken"] == 2


def test_one_failure_then_success_sends_nothing(env):
    env.run(T0, fetch="failed")
    out, s, _ = env.run(T0, fetch="ok")
    assert not out["recovered"] and s.posts == []


def test_unknown_result_counts_as_failure(env):
    env.run(T0, fetch="")
    out, _, _ = env.run(T0, fetch="weird")
    assert out["broken"] == 2


def test_failed_recovery_send_is_retried(env):
    env.run(T0, fetch="failed")
    env.run(T0, fetch="failed")
    out, _, _ = env.run(T0, fetch="ok", session=FakeSession(status=503))
    assert out["recovered"] and not out["sent"]
    out, s, _ = env.run(T0, fetch="ok")
    assert out["recovered"] and out["sent"]


def test_failed_broken_alert_is_retried(env):
    env.run(T0, fetch="failed")
    env.run(T0, fetch="failed", session=FakeSession(status=500))
    out, s, _ = env.run(T0, fetch="failed")
    assert out["broken"] == 3 and out["sent"]


# -- rule 7: one message ------------------------------------------------------------------------

def test_everything_goes_in_one_message(tmp_path):
    e = Env(tmp_path, target="9500")
    flat(e, 8, price=10000, jx=12000)
    e.run(T0, fetch="failed")
    now = e.add(8, flights=[("IT 1", 9000, False), ("JX 703", 11000, False)])
    out, s, _ = e.run(now, fetch="failed")  # second failure in a row + three price rules on the old data
    assert rules_of(out) == ["jx_drop", "new_low", "target"]
    assert len(s.posts) == 1
    body = s.posts[0]["json"]
    assert body["topic"] == TOPIC
    assert body["title"] == "機票追蹤：降價 3 項、抓取中斷"
    msg = body["message"]
    assert "測試航空 IT 1｜每人 NT$9,000｜6 人總價 NT$54,000" in msg
    assert "星宇航空 JX 703｜每人 NT$11,000｜6 人總價 NT$66,000" in msg
    assert "新低：比追蹤首週最低 NT$10,000 低 10.0%（少 NT$1,000）" in msg
    assert "星宇降價：比過去 7 天中位數 NT$12,000 低 8.3%（少 NT$1,000）" in msg
    assert "到目標價：目標每人 NT$9,500，低 NT$500（5.3%）" in msg
    assert "查價連續失敗 2 次" in msg
    assert notify.CHECKOUT_NOTE in msg and "查詢價不等於結帳價" in msg
    assert body["click"] == "https://someone.github.io/flight-price-tracker/"


def test_target_equal_wording(tmp_path):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9500, False)])
    _, s, _ = e.run(now)
    assert "到目標價：等於目標每人 NT$9,500" in s.posts[0]["json"]["message"]


def test_state_file_never_holds_the_topic_or_server(tmp_path):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9400, False)])
    e.run(now)
    e.run(now, fetch="failed")
    e.run(now, fetch="failed")
    text = (e.data / notify.STATE_FILE).read_text(encoding="utf-8")
    assert TOPIC not in text and SERVER not in text and "push.example" not in text
    doc = json.loads(text)
    assert doc["rules"]["test-6p:target"]["notified_price"] == 9400
    assert doc["fetch"]["broken_notified"] is True


def test_nothing_to_send_writes_no_state(env):
    flat(env, 2)
    env.run(T0 + timedelta(days=1))
    assert env.state() is None


def test_broken_state_file_starts_over(env):
    (env.data / notify.STATE_FILE).write_text("{not json", encoding="utf-8")
    out, _, logs = env.run(T0, fetch="failed")
    assert any("格式不符" in x for x in logs)
    assert env.state()["fetch"]["consecutive_failures"] == 1


# -- rule 8: price_basis, purchased -------------------------------------------------------------

def test_no_price_alerts_without_a_confirmed_basis(tmp_path):
    e = Env(tmp_path, basis="", target="9500")
    e.rows = []
    for d in range(8):
        ts = (T0 + timedelta(days=d)).isoformat(timespec="seconds")
        e.rows.append(dict({k: "" for k in OBS_FIELDS}, ts=ts, query_id=Q6, airline="測試航空", flight_number="IT 1",
                           price_raw=str(60000 - d * 3000), status="ok", suspect="false"))
    e.write()
    e.run(T0, fetch="failed")
    out, s, logs = e.run(T0 + timedelta(days=7), fetch="failed")
    assert out["candidates"] == []
    assert any("價格口徑未確認" in x for x in logs)
    assert out["broken"] == 2 and len(s.posts) == 1  # fetch alerts still work


def test_purchased_route_gets_no_price_alerts(tmp_path):
    e = Env(tmp_path, target="9500", purchased="true")
    now = e.add(0, flights=[("IT 1", 9000, False)])
    out, s, _ = e.run(now, fetch="skipped")
    assert out["candidates"] == [] and s.posts == []


def test_per_person_basis_total_is_price_times_adults(tmp_path):
    e = Env(tmp_path, basis="per_person", target="9500")
    ts = T0.isoformat(timespec="seconds")
    e.rows = [{"ts": ts, "query_id": Q6, "airline": "測試航空", "flight_number": "IT 1", "depart_at": "a",
               "arrive_at": "b", "price_raw": "9000", "price_per_person": "9000", "status": "ok", "suspect": "false"}]
    e.write()
    _, s, _ = e.run(T0)
    assert "6 人總價 NT$54,000" in s.posts[0]["json"]["message"]


# -- rule 2: ntfy transport, logs ---------------------------------------------------------------

def test_topic_goes_in_the_json_body_and_never_in_the_url(tmp_path):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9000, False)])
    _, s, _ = e.run(now)
    (p,) = s.posts
    assert p["url"] == SERVER and TOPIC not in p["url"]
    assert p["json"]["topic"] == TOPIC
    assert p["headers"] == {"Content-Type": "application/json"}
    assert p["timeout"] == notify.HTTP_TIMEOUT


@pytest.mark.parametrize("server, expected", [
    (None, "https://ntfy.sh"), ("", "https://ntfy.sh"), ("  ", "https://ntfy.sh"),
    ("ntfy.example.test", "https://ntfy.example.test"), ("https://ntfy.example.test/", "https://ntfy.example.test"),
])
def test_server_default_and_cleanup(server, expected):
    assert notify.Ntfy(FakeSession(), TOPIC, server, print).server == expected


def test_no_topic_skips_without_failing(tmp_path):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9000, False)])
    out, s, logs = e.run(now, topic="")
    assert s.posts == [] and not out["sent"]
    assert any("未設定 NTFY_TOPIC" in x and "不算失敗" in x for x in logs)
    assert e.state() is None or "test-6p:target" not in e.state()["rules"]  # not counted as sent


@pytest.mark.parametrize("session", [
    FakeSession(status=200, text=f"accepted for {TOPIC} at {SERVER}"),
    FakeSession(status=500, text=f"error: topic {TOPIC} on {SERVER}"),
    FakeSession(status=429, text=f"{TOPIC} rate limited"),
    FakeSession(exc=ConnectionError(f"cannot reach {SERVER}/{TOPIC}")),
    FakeSession(exc=TimeoutError(f"{SERVER} {TOPIC}")),
])
def test_logs_never_show_topic_server_or_answer(tmp_path, session, capsys):
    e = Env(tmp_path, target="9500")
    now = e.add(0, flights=[("IT 1", 9000, False)])
    e.run(now, fetch="failed")
    _, _, logs = e.run(now, fetch="failed", session=session)
    text = "\n".join(logs) + capsys.readouterr().out
    assert logs
    for secret in (TOPIC, SERVER, "push.example", "accepted", "rate limited", "cannot reach"):
        assert secret not in text


def test_main_never_fails_the_job(tmp_path, capsys):
    bad = tmp_path / "broken.yml"
    bad.write_text("routes: []\n", encoding="utf-8")
    code = notify.main(["--config", str(bad), "--data", str(tmp_path), "--fetch-result", "ok"],
                       env={"NTFY_TOPIC": TOPIC, "NTFY_SERVER": SERVER}, session=FakeSession())
    assert code == 0
    out = capsys.readouterr().out
    assert "通知步驟發生錯誤" in out and TOPIC not in out and SERVER not in out


def test_main_runs_with_env(tmp_path, capsys):
    e = Env(tmp_path, target="9500")
    e.add(0, flights=[("IT 1", 9000, False)])
    s = FakeSession()
    code = notify.main(["--config", str(e.cfg), "--data", str(e.data), "--fetch-result", "ok"],
                       env={"NTFY_TOPIC": TOPIC, "NTFY_SERVER": SERVER, "GITHUB_REPOSITORY": "someone/x"},
                       now=T0, session=s)
    assert code == 0 and len(s.posts) == 1
    out = capsys.readouterr().out
    assert TOPIC not in out and SERVER not in out


# -- rule 9: test notification ------------------------------------------------------------------

def test_send_test_without_topic_fails_with_reason(capsys):
    code = notify.main(["--test"], env={}, session=FakeSession())
    assert code == 1
    assert "沒有設定 NTFY_TOPIC" in capsys.readouterr().out


def test_send_test_failure_fails(capsys):
    s = FakeSession(status=403, text=f"forbidden {TOPIC}")
    code = notify.main(["--test"], env={"NTFY_TOPIC": TOPIC, "NTFY_SERVER": SERVER}, session=s)
    out = capsys.readouterr().out
    assert code == 1 and "沒有送出" in out and "HTTP 403" in out
    assert TOPIC not in out and SERVER not in out and "forbidden" not in out


def test_send_test_success(capsys):
    s = FakeSession()
    code = notify.main(["--test"], env={"NTFY_TOPIC": TOPIC, "GITHUB_REPOSITORY": "someone/flight-price-tracker"},
                       session=s)
    out = capsys.readouterr().out
    assert code == 0 and "測試通知已送出" in out and TOPIC not in out
    (p,) = s.posts
    assert p["url"] == "https://ntfy.sh" and p["json"]["topic"] == TOPIC
    assert p["json"]["click"] == "https://someone.github.io/flight-price-tracker/"


# -- new low baseline (review of 2026-12-17) --------------------------------------------

def test_new_low_failed_send_is_resent_at_the_same_price(env):
    flat(env, 7)
    now = env.add(7, flights=[("IT 1", 9000, False), ("JX 703", 12000, False)])
    out, s, _ = env.run(now, session=FakeSession(status=502))
    assert rules_of(out) == ["new_low"] and not out["sent"]
    assert "test-6p:new_low" not in (env.state() or {"rules": {}})["rules"]  # baseline unchanged
    now = env.add(7.5, flights=[("IT 1", 9000, False), ("JX 703", 12000, False)])  # same price again
    out, s, _ = env.run(now)
    assert rules_of(out) == ["new_low"] and out["sent"]
    assert "比追蹤首週最低 NT$10,000 低 10.0%" in s.posts[0]["json"]["message"]
    assert env.state()["rules"]["test-6p:new_low"]["notified_price"] == 9000


def test_new_low_without_topic_keeps_the_baseline(env):
    flat(env, 7)
    now = env.add(7, flights=[("IT 1", 9000, False), ("JX 703", 12000, False)])
    out, s, _ = env.run(now, topic="")
    assert rules_of(out) == ["new_low"] and s.posts == []
    now = env.add(7.5, flights=[("IT 1", 9000, False), ("JX 703", 12000, False)])
    out, s, _ = env.run(now)
    assert rules_of(out) == ["new_low"] and out["sent"]


def test_small_drops_add_up_to_three_percent(env):
    flat(env, 7)  # baseline 10000
    now = env.add(7, flights=[("IT 1", 9800, False), ("JX 703", 12000, False)])  # -2%
    out, s, _ = env.run(now)
    assert out["candidates"] == [] and s.posts == []
    now = env.add(8, flights=[("IT 1", 9604, False), ("JX 703", 12000, False)])  # another -2%: 3.96% in all
    out, s, _ = env.run(now)
    (c,) = out["candidates"]
    assert c.rule == "new_low" and c.reference == 10000 and c.ref_kind == "first_week"
    assert "比追蹤首週最低 NT$10,000 低 4.0%（少 NT$396）" in s.posts[0]["json"]["message"]


def test_new_low_next_alert_is_against_the_price_sent(env):
    flat(env, 7)
    now = env.add(7, flights=[("IT 1", 9000, False), ("JX 703", 12000, False)])
    env.run(now)
    now = env.add(8, flights=[("IT 1", 8800, False), ("JX 703", 12000, False)])  # 2.2% below 9000
    assert env.run(now)[0]["candidates"] == []
    now = env.add(9, flights=[("IT 1", 8730, False), ("JX 703", 12000, False)])  # 3% below 9000
    out, s, _ = env.run(now)
    (c,) = out["candidates"]
    assert c.reference == 9000 and c.ref_kind == "notified"
    assert "新低：比上次通知價 NT$9,000 低 3.0%（少 NT$270）" in s.posts[0]["json"]["message"]


def test_new_low_does_not_repeat_after_a_rebound(env):
    flat(env, 7)
    now = env.add(7, flights=[("IT 1", 9000, False), ("JX 703", 12000, False)])
    assert rules_of(env.run(now)[0]) == ["new_low"]
    now = env.add(8, flights=[("IT 1", 11000, False), ("JX 703", 12000, False)])  # back up
    out, _, logs = env.run(now)
    assert out["candidates"] == [] and not any("回到門檻以上" in x for x in logs)
    assert env.state()["rules"]["test-6p:new_low"]["notified_price"] == 9000  # baseline never goes up
    now = env.add(9, flights=[("IT 1", 9000, False), ("JX 703", 12000, False)])  # back to the same price
    out, s, _ = env.run(now)
    assert out["candidates"] == [] and s.posts == []


def test_suspect_low_price_does_not_move_the_baseline(env):
    flat(env, 7)
    now = env.add(7, flights=[("IT 1", 5000, True), ("JX 703", 12000, False)])
    out, s, _ = env.run(now)
    assert out["candidates"] == [] and s.posts == []
    assert env.state() is None or "test-6p:new_low" not in env.state()["rules"]
    now = env.add(7.5, flights=[("IT 1", 5000, False), ("JX 703", 12000, False)])  # the price holds
    out, s, _ = env.run(now)
    (c,) = out["candidates"]
    assert c.rule == "new_low" and c.reference == 10000
    assert env.state()["rules"]["test-6p:new_low"]["notified_price"] == 5000


def test_baseline_ignores_suspect_points_in_the_first_week(env):
    env.add(0, flights=[("IT 1", 5000, True)])  # suspect: left out of the first-week lowest
    for d in range(1, 7):
        env.add(d, flights=[("IT 1", 10000, False)])
    now = env.add(7, flights=[("IT 1", 9700, False)])
    (c,) = env.run(now)[0]["candidates"]
    assert c.reference == 10000


def test_baseline_without_a_usable_first_week_point(env):
    for d in range(7):
        env.add(d, no_nonstop=True)
    now = env.add(7, flights=[("IT 1", 10000, False)])  # first usable point: it becomes the baseline
    out, s, _ = env.run(now)
    assert out["candidates"] == [] and s.posts == []
    now = env.add(8, flights=[("IT 1", 9701, False)])
    assert env.run(now)[0]["candidates"] == []
    now = env.add(9, flights=[("IT 1", 9700, False)])
    (c,) = env.run(now)[0]["candidates"]
    assert c.rule == "new_low" and c.reference == 10000 and c.ref_kind == "first_week"


def test_first_week_ends_seven_days_after_the_first_record(env):
    flat(env, 7)
    env.add(7, flights=[("IT 1", 8000, False), ("JX 703", 12000, False)])  # day 7 is after the first week
    now = env.add(8, flights=[("IT 1", 9700, False), ("JX 703", 12000, False)])
    (c,) = env.run(now)[0]["candidates"]
    assert c.reference == 10000  # day 7's 8000 was never sent, so the baseline stays 10000
