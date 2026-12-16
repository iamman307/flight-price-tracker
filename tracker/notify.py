"""Price-drop and fetch-health alerts through ntfy (docs/PLAN.md §5, T012).

Runs in fetch.yml after the price query and before data/ is committed, also when the query failed.
It never fails the job: any problem is logged (type only) and the exit code stays 0.

Price rules, always on the per-person price of the group query (the query with the most adults,
6 people today), and only when price_basis is confirmed (total or per_person):

a. new_low  — tracked for 7 days or more, and at least 3% below the baseline. The baseline starts
              as the lowest non-suspect price of the first 7 days (or, when there is none, the first
              non-suspect point after them). Only a successful send moves it, down to the price that
              was sent, and it is stored in alert_state.json. It never goes up, so new_low has no
              re-arm, and small drops add up until they reach 3%.
b. jx_drop  — tracked for 7 days or more, and the cheapest 星宇 (JX) flight is at least 5% below
              the median of 星宇 points in the 7 days before this point.
c. target   — target_price (per person) is set and the price is at or below it. No 7-day wait.

"This point" is the cheapest flight (all airlines, or JX only) of the latest run in
observations.csv, as the site draws it. A suspect point is never alerted on and never moves the
baseline. The first-week lowest and the median leave out this point and every suspect point, so the
next run can still alert when the price holds.

No repeat for b and c: once one has alerted, it alerts again only when the price is at least 3%
below the price last sent, or after the price went back over the threshold (a non-suspect point
where the rule does not hold re-arms it). A send that fails, or is skipped because NTFY_TOPIC is
not set, is not "alerted": the state and the baseline stay as they were, and the next run sends if
the rule still holds, or drops it if not.

Fetch health: two failed runs in a row (quota included) send one alert; the next successful run
after that sends one recovery alert. A skipped run (purchased, or the departure day has come)
counts as neither.

Everything of one run goes into ONE ntfy message (JSON publish to the server root). The state is
data/alert_state.json; it never holds the topic and is not deployed to the site.

NTFY_TOPIC (required to send) and NTFY_SERVER (optional, default https://ntfy.sh) come only from
the environment. The topic is a secret: it is never logged, never put in a URL, and neither is the
server address or the server's answer.

Usage:
    python -m tracker.notify --fetch-result ok|failed|quota|skipped
    python -m tracker.notify --test        # one test notification (ntfy-test.yml); exit 1 on failure
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from tracker.parse import PRICE_BASES, STATUS_OK
from tracker.update import (DEFAULT_CONFIG, DEFAULT_DATA, JX_PREFIX, TW, load_routes, read_observations,
                            skip_reason, write_json)

NTFY_DEFAULT_SERVER = "https://ntfy.sh"
HTTP_TIMEOUT = 15
STATE_FILE = "alert_state.json"
STATE_VERSION = 1

TRACK_DAYS = 7          # rules a and b start after this many days of tracking
NEW_LOW_PERCENT = 3     # a: at least 3% below the previous lowest
JX_DROP_PERCENT = 5     # b: at least 5% below the 7-day median
JX_WINDOW_DAYS = 7
FAIL_ALERT_AFTER = 2    # failed runs in a row before the fetch alert
REALERT_PERCENT = 3     # after an alert: at least 3% below the price last sent

RULE_NEW_LOW = "new_low"
RULE_JX_DROP = "jx_drop"
RULE_TARGET = "target"
RULES = (RULE_NEW_LOW, RULE_JX_DROP, RULE_TARGET)

FETCH_OK = "ok"
FETCH_SKIPPED = "skipped"
FETCH_FAILED_RESULTS = ("failed", "quota")  # anything unknown also counts as a failure

CHECKOUT_NOTE = "查詢價不等於結帳價，下單前請到航空公司官網確認。"


# ---------- data ----------

@dataclass(frozen=True)
class Point:
    """The cheapest flight of one run (all airlines, or 星宇 only)."""
    ts: datetime
    ts_text: str
    per_person: int
    total: int
    airline: str
    flight_number: str
    suspect: bool


@dataclass(frozen=True)
class Candidate:
    """A rule that holds on the latest point and has not alerted at this price yet."""
    key: str
    rule: str
    point: Point
    adults: int
    reference: int | None  # baseline, median or target
    percent: float | None  # how far below the reference, in %
    ref_kind: str = ""     # new_low only: "first_week" or "notified"


def _ts(text: str) -> datetime:
    return datetime.fromisoformat(text)


def query_points(rows: list[dict], query_id: str, adults: int, basis: str) -> dict:
    """Per run (ts) of one query: the cheapest point of all airlines and of 星宇.

    Returns {"first": datetime|None, "runs": [(ts_text, all_point|None, jx_point|None), ...]}
    in file order. A "no nonstop" run has no points.
    """
    runs: dict[str, list[dict]] = {}
    order: list[str] = []
    for r in rows:
        if r.get("query_id") != query_id:
            continue
        ts = r.get("ts") or ""
        if ts not in runs:
            runs[ts] = []
            order.append(ts)
        runs[ts].append(r)

    def point(ts_text: str, r: dict) -> Point:
        ppp = int(r["price_per_person"])
        total = int(r["price_raw"]) if basis == "total" else ppp * adults
        return Point(_ts(ts_text), ts_text, ppp, total, r.get("airline") or "", r.get("flight_number") or "",
                     r.get("suspect") == "true")

    out = []
    for ts_text in order:
        priced = [r for r in runs[ts_text]
                  if r.get("status") == STATUS_OK and r.get("price_per_person") and r.get("price_raw")]
        priced.sort(key=lambda r: int(r["price_per_person"]))  # stable: ties keep file order
        jx = [r for r in priced if (r.get("flight_number") or "").upper().startswith(JX_PREFIX)]
        out.append((ts_text, point(ts_text, priced[0]) if priced else None, point(ts_text, jx[0]) if jx else None))
    return {"first": _ts(order[0]) if order else None, "runs": out}


def group_query(route: dict) -> dict:
    """The query with the most adults (6 people). PLAN §5: rules use the group query only."""
    return max(route["queries"], key=lambda q: int(q["adults"]))


def target_of(route: dict, log: Callable[[str], None]) -> int | None:
    t = route.get("target_price")
    if t in (None, ""):
        return None
    if isinstance(t, bool) or not isinstance(t, int) or t <= 0:
        log(f"{route['id']}：target_price 不是正整數，略過目標價規則")
        return None
    return t


def below_percent(price: int, reference: int) -> float:
    return round((reference - price) * 100 / reference, 1)


def at_least_below(price: int, reference: int | float, percent: int) -> bool:
    return price * 100 <= reference * (100 - percent)


def evaluate_route(route: dict, rows: list[dict], log: Callable[[str], None],
                   rules_state: dict | None = None) -> list[tuple[str, str, Any]]:
    """Each rule of the route's group query on its latest point.

    Returns [(key, rule, outcome)], outcome is None (cannot be judged: no point, suspect point,
    not tracked long enough, no history), False (rule does not hold) or a Candidate-like tuple
    (point, reference, percent[, ref_kind]) when it holds. rules_state (alert_state.json "rules")
    gives the new_low baseline after an alert.
    """
    rules_state = rules_state or {}
    q = group_query(route)
    qid, adults, basis = q["query_id"], int(q["adults"]), route.get("price_basis")
    data = query_points(rows, qid, adults, basis)
    if not data["runs"]:
        log(f"{qid}：還沒有紀錄，不檢查降價")
        return []
    ts_text, cur_all, cur_jx = data["runs"][-1]
    earlier = data["runs"][:-1]
    out: list[tuple[str, str, Any]] = []

    def tracked(p: Point) -> bool:
        return p.ts - data["first"] >= timedelta(days=TRACK_DAYS)

    # a. new low against the baseline
    key = f"{qid}:{RULE_NEW_LOW}"
    if cur_all is None or cur_all.suspect or not tracked(cur_all):
        out.append((key, RULE_NEW_LOW, None))
    else:
        week_end = data["first"] + timedelta(days=TRACK_DAYS)
        usable = [p for _, p, _ in data["runs"] if p is not None and not p.suspect]
        first_week = [p.per_person for p in usable if p.ts < week_end]
        # no usable point in the first week: the first usable point after it (this one, at the latest)
        base = min(first_week) if first_week else usable[0].per_person
        kind = "first_week"
        notified = (rules_state.get(key) or {}).get("notified_price")
        if notified is not None and notified <= base:  # the baseline only goes down
            base, kind = notified, "notified"
        holds = at_least_below(cur_all.per_person, base, NEW_LOW_PERCENT)
        out.append((key, RULE_NEW_LOW,
                    (cur_all, base, below_percent(cur_all.per_person, base), kind) if holds else False))

    # b. 星宇 drop against the 7-day median
    key = f"{qid}:{RULE_JX_DROP}"
    if cur_jx is None or cur_jx.suspect or not tracked(cur_jx):
        out.append((key, RULE_JX_DROP, None))
    else:
        start = cur_jx.ts - timedelta(days=JX_WINDOW_DAYS)
        window = [p.per_person for _, _, p in earlier if p is not None and not p.suspect and start <= p.ts < cur_jx.ts]
        if not window:
            out.append((key, RULE_JX_DROP, None))
        else:
            med = statistics.median(window)
            holds = at_least_below(cur_jx.per_person, med, JX_DROP_PERCENT)
            ref = int(round(med))
            out.append((key, RULE_JX_DROP, (cur_jx, ref, below_percent(cur_jx.per_person, med)) if holds else False))

    # c. target price (per person), no 7-day wait
    target = target_of(route, log)
    if target is not None:
        key = f"{qid}:{RULE_TARGET}"
        if cur_all is None or cur_all.suspect:
            out.append((key, RULE_TARGET, None))
        else:
            holds = cur_all.per_person <= target
            out.append((key, RULE_TARGET, (cur_all, target, below_percent(cur_all.per_person, target)) if holds else False))

    if cur_all is not None and cur_all.suspect:
        log(f"{qid}：這次最低價標記 suspect（變動超過 40%），不通知")
    if cur_jx is not None and cur_jx.suspect:
        log(f"{qid}：這次星宇價格標記 suspect（變動超過 40%），不通知")
    return out


# ---------- state ----------

def empty_state() -> dict:
    return {"version": STATE_VERSION, "fetch": {"consecutive_failures": 0, "broken_notified": False}, "rules": {}}


def load_state(path: Path, log: Callable[[str], None]) -> dict:
    if not path.exists():
        return empty_state()
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        fetch = doc["fetch"]
        rules = doc["rules"]
        if (not isinstance(fetch, dict) or not isinstance(rules, dict)
                or not isinstance(fetch.get("consecutive_failures"), int)
                or not isinstance(fetch.get("broken_notified"), bool)):
            raise ValueError
        state = empty_state()
        state["fetch"] = {"consecutive_failures": fetch["consecutive_failures"],
                          "broken_notified": fetch["broken_notified"]}
        for k, v in rules.items():
            if isinstance(v, dict) and (v.get("notified_price") is None or isinstance(v.get("notified_price"), int)):
                state["rules"][k] = {"notified_price": v.get("notified_price"), "notified_at": v.get("notified_at"),
                                     "point_ts": v.get("point_ts")}
        return state
    except Exception:  # noqa: BLE001 - a broken state file must not stop the run
        log(f"{STATE_FILE} 格式不符，從頭開始記錄通知狀態")
        return empty_state()


# ---------- message ----------

def site_url(env: dict) -> str | None:
    if env.get("SITE_URL"):
        return env["SITE_URL"].rstrip("/") + "/"
    repo = env.get("GITHUB_REPOSITORY") or ""
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner.lower()}.github.io/{name}/"
    return None


def fmt(n: int | float) -> str:
    return f"NT${int(round(n)):,}"


def price_line(c: Candidate) -> str:
    p = c.point
    head = f"{p.airline} {p.flight_number}｜每人 {fmt(p.per_person)}｜{c.adults} 人總價 {fmt(p.total)}"
    diff = (c.reference or 0) - p.per_person
    if c.rule == RULE_NEW_LOW:
        since = "上次通知價" if c.ref_kind == "notified" else "追蹤首週最低"
        why = f"新低：比{since} {fmt(c.reference)} 低 {c.percent}%（少 {fmt(diff)}）"
    elif c.rule == RULE_JX_DROP:
        why = f"星宇降價：比過去 {JX_WINDOW_DAYS} 天中位數 {fmt(c.reference)} 低 {c.percent}%（少 {fmt(diff)}）"
    else:
        why = (f"到目標價：目標每人 {fmt(c.reference)}，低 {fmt(diff)}（{c.percent}%）" if diff > 0
               else f"到目標價：等於目標每人 {fmt(c.reference)}")
    return f"{head}\n{why}"


def build_message(candidates: list[Candidate], broken: int | None, recovered: bool, env: dict) -> dict:
    """One ntfy JSON publish (without the topic) for everything of this run."""
    parts, lines = [], []
    if candidates:
        parts.append(f"降價 {len(candidates)} 項")
        lines.extend(price_line(c) for c in candidates)
    if broken is not None:
        parts.append("抓取中斷")
        lines.append(f"查價連續失敗 {broken} 次，網站上的價格可能不是最新。")
    if recovered:
        parts.append("抓取恢復")
        lines.append("查價已恢復正常。")
    if candidates:
        lines.append(CHECKOUT_NOTE)
    body = {"title": "機票追蹤：" + "、".join(parts), "message": "\n\n".join(lines),
            "tags": ["airplane"], "priority": 4 if candidates else 3}
    url = site_url(env)
    if url:
        body["click"] = url
    return body


# ---------- ntfy ----------

class Ntfy:
    def __init__(self, session, topic: str | None, server: str | None, log: Callable[[str], None]):
        self.s = session
        self.topic = (topic or "").strip()
        srv = (server or "").strip() or NTFY_DEFAULT_SERVER
        if "://" not in srv:
            srv = "https://" + srv
        self.server = srv.rstrip("/")
        self.log = log

    def available(self) -> bool:
        return bool(self.topic)

    def publish(self, body: dict) -> bool:
        # the topic goes in the JSON body only; the log never shows topic, server or the answer
        try:
            r = self.s.post(self.server, json={"topic": self.topic, **body}, timeout=HTTP_TIMEOUT,
                            headers={"Content-Type": "application/json"})
            status = int(r.status_code)
        except Exception as exc:  # noqa: BLE001
            self.log(f"ntfy 推播失敗（{type(exc).__name__}）")
            return False
        if 200 <= status < 300:
            return True
        self.log(f"ntfy 推播失敗（HTTP {status}）")
        return False


# ---------- the run ----------

def run(config: Path, data_dir: Path, fetch_result: str, now: datetime, ntfy: Ntfy, env: dict,
        log: Callable[[str], None] = print) -> dict:
    now = now.astimezone(TW)
    now_text = now.isoformat(timespec="seconds")
    state_path = data_dir / STATE_FILE
    state = load_state(state_path, log)
    before = json.dumps(state, sort_keys=True)

    # fetch health (rule 6)
    fs = state["fetch"]
    broken = None
    recovered = False
    if fetch_result == FETCH_SKIPPED:
        log("這次停查（已購票或已到出發日），不計入抓取失敗")
    elif fetch_result == FETCH_OK:
        fs["consecutive_failures"] = 0
        recovered = fs["broken_notified"]
    else:
        fs["consecutive_failures"] += 1
        log(f"查價失敗（連續 {fs['consecutive_failures']} 次）")
        if fs["consecutive_failures"] >= FAIL_ALERT_AFTER and not fs["broken_notified"]:
            broken = fs["consecutive_failures"]

    # price rules (rules 3-5)
    candidates: list[Candidate] = []
    routes = load_routes(config)
    rows = read_observations(data_dir / "observations.csv")
    for route in routes:
        reason = skip_reason(route, now.date())
        if reason:
            log(f"{route['id']}：{reason}，不發價格通知")
            continue
        if route.get("price_basis") not in PRICE_BASES:
            log(f"{route['id']}：價格口徑未確認，不發價格通知")
            continue
        adults = int(group_query(route)["adults"])
        for key, rule, outcome in evaluate_route(route, rows, log, state["rules"]):
            notified = (state["rules"].get(key) or {}).get("notified_price")
            if outcome is None:
                continue  # cannot be judged this time: neither alert nor re-arm
            if outcome is False:
                if notified is not None and rule != RULE_NEW_LOW:  # new_low's baseline never goes back up
                    log(f"{key}：價格回到門檻以上，下次成立會再通知")
                    state["rules"].pop(key, None)  # re-armed
                continue
            point, ref, pct, *kind = outcome
            if (rule != RULE_NEW_LOW and notified is not None
                    and not at_least_below(point.per_person, notified, REALERT_PERCENT)):
                continue  # already alerted, and not 3% below the price sent
            candidates.append(Candidate(key, rule, point, adults, ref, pct, kind[0] if kind else ""))

    sent = False
    if not candidates and broken is None and not recovered:
        log("沒有需要通知的事項")
    elif not ntfy.available():
        log(f"未設定 NTFY_TOPIC，略過推播（不算失敗）；本來要通知 {len(candidates)} 項降價"
            + ("、抓取中斷" if broken is not None else "") + ("、抓取恢復" if recovered else ""))
    else:
        body = build_message(candidates, broken, recovered, env)
        if ntfy.publish(body):
            sent = True
            log(f"ntfy：已推播 1 則（{body['title']}）")
            for c in candidates:
                state["rules"][c.key] = {"notified_price": c.point.per_person, "notified_at": now_text,
                                         "point_ts": c.point.ts_text}
            if broken is not None:
                fs["broken_notified"] = True
            if recovered:
                fs["broken_notified"] = False
        else:
            log("這次沒送出，不算通知過，下次執行會重新檢查並補送")

    if json.dumps(state, sort_keys=True) != before:
        state["updated_at"] = now_text
        write_json(state_path, state)
    return {"sent": sent, "candidates": candidates, "broken": broken, "recovered": recovered}


def send_test(ntfy: Ntfy, env: dict, log: Callable[[str], None] = print) -> int:
    """One test notification. Exit 1 (with the reason) when NTFY_TOPIC is missing or sending fails."""
    if not ntfy.available():
        log("::error::沒有設定 NTFY_TOPIC。請到 repo 的 Settings → Secrets and variables → Actions → "
            "New repository secret，Name 填 NTFY_TOPIC、Value 填 ntfy 主題名稱，再重跑 ntfy-test。")
        return 1
    body = {"title": "機票追蹤：測試通知", "message": "收到這則代表 ntfy 設定成功。之後機票降價會在這裡通知你。",
            "tags": ["white_check_mark"], "priority": 3}
    url = site_url(env)
    if url:
        body["click"] = url
    if ntfy.publish(body):
        log("ntfy：測試通知已送出")
        return 0
    log("::error::測試通知沒有送出（原因見上一行）。請確認 NTFY_TOPIC，若有設定 NTFY_SERVER 也請確認。")
    return 1


def main(argv: list[str] | None = None, env: dict | None = None, now: datetime | None = None,
         session=None) -> int:
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--fetch-result", default="failed",
                    help="result output of the fetch step: ok, failed, quota or skipped (empty = failed)")
    ap.add_argument("--test", action="store_true", help="send one test notification and exit")
    args = ap.parse_args(argv)

    def log(msg: str) -> None:
        print(msg, flush=True)

    if session is None:
        import requests
        session = requests.Session()
    ntfy = Ntfy(session, env.get("NTFY_TOPIC"), env.get("NTFY_SERVER"), log)
    if args.test:
        return send_test(ntfy, env, log)
    try:
        run(args.config, args.data, (args.fetch_result or "failed").strip(), now or datetime.now(TW), ntfy, env, log)
    except Exception as exc:  # noqa: BLE001 - alerts never fail the job; log the type only
        log(f"通知步驟發生錯誤（{type(exc).__name__}），略過；資料照常 commit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
