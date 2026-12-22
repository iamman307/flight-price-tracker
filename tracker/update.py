"""Scheduled fetch: query every active route, then update data/ (docs/PLAN.md §1, §3, §4).

Order of a run:
1. Skip a route that is `purchased: true`, or whose departure day (Taiwan date) has come.
   No route left: no request, latest.json gets `stopped` once so the site can say so, exit 0.
2. Quota: every request, retries included, counts in data/usage.json for the current month
   (Taiwan time). Before querying, the worst case of this run (queries × (1 + retries)) must fit
   under the 230 limit; otherwise nothing is queried and the run fails (exit 1).
3. Query and parse each query in turn. The first failure stops the run: no later query is sent.
4. Only when every query succeeded are observations.csv, latest.json and insights.json written.
   On any failure the price data stays untouched, only usage.json is written, and the run fails.

The workflow (.github/workflows/fetch.yml) commits data/ and opens, updates or closes the
`fetch-broken` issue from the exit code and the `fetched` step output.

Usage: python -m tracker.update [--config config/routes.yml] [--data data]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

from tracker.client import DEFAULT_RETRIES, FlightsError, SerpApiClient, round_trip_params
from tracker.parse import PRICE_BASES, STATUS_OK, ParseError, QueryResult, parse, per_person

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "routes.yml"
DEFAULT_DATA = ROOT / "data"

TW = timezone(timedelta(hours=8))  # Taiwan has no daylight saving time
QUOTA_LIMIT = 230  # free plan is 250/month; stop well before it (AGENTS.md)
SUSPECT_PERCENT = 40  # a change of more than 40% from the flight's previous price is suspect
JX_PREFIX = "JX"  # 星宇航空, shown on its own (PLAN §0)

OBS_FIELDS = ["ts", "query_id", "airline", "flight_number", "depart_at", "arrive_at",
              "price_raw", "price_per_person", "status", "suspect"]
INSIGHTS_SOURCE = "Google Flights 的 price_insights（經 SerpApi），不是本 repo 自己累積的紀錄"
STOP_PURCHASED = "purchased"
STOP_DEPARTED = "departed"
BASIS_NOTE = {"total": "全部乘客的來回總價", "per_person": "每人來回價"}


class ConfigError(Exception):
    pass


class QuotaExceeded(Exception):
    pass


# ---------- config ----------

def load_routes(path: Path) -> list[dict]:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    routes = doc.get("routes") or []
    if not routes:
        raise ConfigError("routes.yml 沒有任何航線")
    ids: set[str] = set()
    for r in routes:
        for key in ("id", "departure_id", "arrival_id", "outbound_date", "return_date", "currency", "hl", "gl"):
            if not r.get(key):
                raise ConfigError(f"航線缺少 {key}")
        if r.get("price_basis") not in (None, *PRICE_BASES):
            raise ConfigError(f"{r['id']}: price_basis 只能是 total、per_person 或空白")
        if not isinstance(r.get("purchased", False), bool):
            raise ConfigError(f"{r['id']}: purchased 只能是 true 或 false")
        date.fromisoformat(str(r["outbound_date"]))
        queries = r.get("queries") or []
        if not queries:
            raise ConfigError(f"{r['id']}: 沒有查詢")
        for q in queries:
            if not q.get("query_id") or int(q.get("adults") or 0) < 1:
                raise ConfigError(f"{r['id']}: 查詢缺少 query_id 或 adults")
            if q["query_id"] in ids:
                raise ConfigError(f"query_id 重複：{q['query_id']}")
            ids.add(q["query_id"])
    return routes


def stop_code(route: dict, today: date) -> str | None:
    """Why the route is no longer queried, None while it still is."""
    if route.get("purchased"):
        return STOP_PURCHASED
    if today >= date.fromisoformat(str(route["outbound_date"])):
        return STOP_DEPARTED
    return None


def skip_reason(route: dict, today: date) -> str | None:
    code = stop_code(route, today)
    if code == STOP_PURCHASED:
        return "已購票（purchased: true），停查"
    if code == STOP_DEPARTED:
        return f"台灣日期 {today.isoformat()} 已到出發日 {route['outbound_date']}，停查"
    return None


# ---------- files ----------

def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    os.replace(tmp, path)


def write_json(path: Path, doc: Any) -> None:
    write_atomic(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")


def load_usage(path: Path, month: str) -> dict:
    """This month's usage. A different month (or no file) starts again at 0."""
    if path.exists():
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("month") == month:
            count = doc.get("count")
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise ConfigError("usage.json 的 count 不是非負整數")
            return {"month": month, "count": count, "limit": QUOTA_LIMIT}
    return {"month": month, "count": 0, "limit": QUOTA_LIMIT}


def read_observations(path: Path) -> list[dict]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is not None and reader.fieldnames != OBS_FIELDS:
        raise ConfigError("observations.csv 的欄位與 PLAN §3 不符")
    return list(reader)


def previous_prices(rows: list[dict]) -> dict[tuple[str, str], int]:
    """The last recorded price_raw of each (query_id, flight_number)."""
    last: dict[tuple[str, str], int] = {}
    for r in rows:
        if r.get("status") == STATUS_OK and r.get("price_raw"):
            last[(r["query_id"], r["flight_number"])] = int(r["price_raw"])
    return last


def is_suspect(new: int, old: int | None) -> bool:
    """True when the price moved more than 40% from the previous one (exactly 40% is not suspect)."""
    if not old:
        return False
    return abs(new - old) * 100 > old * SUSPECT_PERCENT


# ---------- building the data ----------

def observation_rows(ts: str, result: QueryResult, basis: str | None,
                     prev: dict[tuple[str, str], int]) -> list[dict]:
    if result.status != STATUS_OK:
        # "no nonstop" is a valid result: one row, prices left empty (never 0, never the old price)
        return [dict({k: "" for k in OBS_FIELDS}, ts=ts, query_id=result.query_id,
                     status=result.status, suspect="false")]
    rows = []
    for f in result.flights:
        ppp = per_person(f.price_raw, result.adults, basis)
        rows.append({
            "ts": ts, "query_id": result.query_id, "airline": f.airline, "flight_number": f.flight_number,
            "depart_at": f.depart_at, "arrive_at": f.arrive_at, "price_raw": str(f.price_raw),
            "price_per_person": "" if ppp is None else str(ppp), "status": result.status,
            "suspect": "true" if is_suspect(f.price_raw, prev.get((result.query_id, f.flight_number))) else "false",
        })
    return rows


def _flight_doc(row: dict) -> dict:
    ppp = row["price_per_person"]
    return {
        "airline": row["airline"], "flight_number": row["flight_number"],
        "depart_at": row["depart_at"], "arrive_at": row["arrive_at"],
        "price_raw": int(row["price_raw"]), "price_per_person": int(ppp) if ppp else None,
        "suspect": row["suspect"] == "true",
    }


def latest_doc(ts: str, routes: list[dict], results: dict[str, QueryResult],
               rows: dict[str, list[dict]]) -> dict:
    out = {"updated_at": ts, "routes": []}
    for r in routes:
        basis = r.get("price_basis")
        route_doc = {
            "id": r["id"], "departure_id": r["departure_id"], "arrival_id": r["arrival_id"],
            "outbound_date": str(r["outbound_date"]), "return_date": str(r["return_date"]),
            "nonstop": bool(r.get("nonstop")), "price_basis": basis,
            "price_basis_note": BASIS_NOTE.get(basis, "價格口徑未確認"),
            "queries": [],
        }
        for q in r["queries"]:
            res = results[q["query_id"]]
            flights = [_flight_doc(x) for x in rows[q["query_id"]] if x["status"] == STATUS_OK]
            jx = [f for f in flights if f["flight_number"].upper().startswith(JX_PREFIX)]
            route_doc["queries"].append({
                "query_id": q["query_id"], "adults": int(q["adults"]), "status": res.status,
                "flights": flights,
                "cheapest": flights[0] if flights else None,
                "cheapest_jx": jx[0] if jx else None,
            })
        out["routes"].append(route_doc)
    return out


def mark_stopped(path: Path, codes: dict[str, str | None], log: Callable[[str], None]) -> None:
    """Note in latest.json why its routes are no longer queried; prices and updated_at stay as they were.

    Written only when it changes, so the runs after the first have nothing to commit. A later
    successful fetch writes the file anew, without the note.
    """
    if not path.exists():
        return
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        changed = False
        for route in doc["routes"]:
            code = codes.get(route["id"])
            if code and route.get("stopped") != code:
                route["stopped"] = code
                changed = True
    except (ValueError, KeyError, TypeError, AttributeError):
        log(f"{path.name} 格式不符，沒有註明停查")
        return
    if changed:
        write_json(path, doc)
        log(f"{path.name} 已註明停查")


def insights_doc(ts: str, results: dict[str, QueryResult]) -> dict:
    queries = {}
    for qid, res in results.items():
        queries[qid] = ({"available": True, **res.insights} if res.insights is not None
                        else {"available": False})
    return {"source": INSIGHTS_SOURCE, "updated_at": ts, "queries": queries}


# ---------- the run ----------

class BudgetClient(SerpApiClient):
    """A client that never sends more than `budget` requests, retries included."""

    budget: int = 0

    def search(self, params, label="query"):
        remaining = self.budget - self.requests_made
        if remaining <= 0:
            raise QuotaExceeded(f"{label}: 已達本月額度 {QUOTA_LIMIT}，不再發請求")
        base = self.retries
        self.retries = min(base, remaining - 1)
        try:
            return super().search(params, label)
        finally:
            self.retries = base


def run(config: Path, data_dir: Path, now: datetime,
        make_client: Callable[[], SerpApiClient], log: Callable[[str], None] = print) -> dict:
    """Do one run. Returns {"result": ok|skipped|failed|quota, "fetched": bool, "exit": int}."""
    now = now.astimezone(TW)
    ts = now.isoformat(timespec="seconds")
    routes = load_routes(config)

    active = []
    for r in routes:
        reason = skip_reason(r, now.date())
        if reason:
            log(f"{r['id']}：{reason}")
        else:
            active.append(r)
    if not active:
        log("沒有需要查詢的航線，不發任何請求。")
        mark_stopped(data_dir / "latest.json", {r["id"]: stop_code(r, now.date()) for r in routes}, log)
        return {"result": "skipped", "fetched": False, "exit": 0}

    usage_path = data_dir / "usage.json"
    usage = load_usage(usage_path, now.strftime("%Y-%m"))
    queries = [(r, q) for r in active for q in r["queries"]]
    worst = len(queries) * (1 + DEFAULT_RETRIES)
    if usage["count"] + worst > QUOTA_LIMIT:
        log(f"額度：{usage['month']} 已用 {usage['count']} 次，本次最多 {worst} 次，"
            f"會超過上限 {QUOTA_LIMIT}，不查詢。")
        return {"result": "quota", "fetched": False, "exit": 1}

    obs_path = data_dir / "observations.csv"
    old_rows = read_observations(obs_path)  # read before any request: a bad file fails early
    prev = previous_prices(old_rows)

    client = make_client()
    client.budget = QUOTA_LIMIT - usage["count"]
    results: dict[str, QueryResult] = {}
    error = ""
    try:
        try:
            for r, q in queries:
                qid = q["query_id"]
                data = client.search(round_trip_params(r, q["adults"]), label=qid)
                results[qid] = parse(data, qid, int(q["adults"]))
                for note in results[qid].notes:
                    log(f"{qid}：{note}")
                log(f"{qid}：{results[qid].status}，直飛 {len(results[qid].flights)} 班")
        except (FlightsError, ParseError, QuotaExceeded) as exc:
            error = str(exc)  # these messages are already sanitized
        except Exception as exc:  # noqa: BLE001 - any other error: log the type only (may carry a URL or key)
            error = f"未預期的錯誤（{type(exc).__name__}）"
    finally:
        # whatever happened, the requests already sent are counted before the run fails
        usage["count"] += client.requests_made
        usage["updated_at"] = ts
        write_json(usage_path, usage)
        log(f"本次請求 {client.requests_made} 次（含重試），{usage['month']} 累計 {usage['count']} 次。")

    if error:
        log(f"失敗，價格資料不變：{error}")
        return {"result": "failed", "fetched": False, "exit": 1}

    new_rows: dict[str, list[dict]] = {}
    for r, q in queries:
        qid = q["query_id"]
        new_rows[qid] = observation_rows(ts, results[qid], r.get("price_basis"), prev)
        for row in new_rows[qid]:
            if row["suspect"] == "true":
                log(f"{qid}：{row['flight_number']} 價格變動超過 40%，標記 suspect")

    existing = obs_path.read_text(encoding="utf-8") if obs_path.exists() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=OBS_FIELDS, lineterminator="\n")
    if not existing.strip():
        writer.writeheader()
    for rows in new_rows.values():
        writer.writerows(rows)
    write_atomic(obs_path, existing + buf.getvalue())
    write_json(data_dir / "latest.json", latest_doc(ts, active, results, new_rows))
    write_json(data_dir / "insights.json", insights_doc(ts, results))
    log(f"已寫入 {sum(len(v) for v in new_rows.values())} 列觀測。")
    return {"result": "ok", "fetched": True, "exit": 0}


def _write_outputs(outcome: dict, env: dict) -> None:
    path = env.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"result={outcome['result']}\nfetched={'true' if outcome['fetched'] else 'false'}\n")


def main(argv: list[str] | None = None, env: dict | None = None, now: datetime | None = None) -> int:
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    args = ap.parse_args(argv)
    lines: list[str] = []

    def log(msg: str) -> None:
        lines.append(msg)
        print(msg, flush=True)

    try:
        outcome = run(args.config, args.data, now or datetime.now(TW),
                      lambda: BudgetClient.from_env(env), log)
    except (ConfigError, FlightsError, ValueError, OSError) as exc:
        log(f"失敗：{exc}")
        outcome = {"result": "failed", "fetched": False, "exit": 1}
    except Exception as exc:  # noqa: BLE001 - log the type only, never the content
        log(f"失敗：未預期的錯誤（{type(exc).__name__}）")
        outcome = {"result": "failed", "fetched": False, "exit": 1}
    _write_outputs(outcome, env)
    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## 機票排程查價\n\n" + "\n".join(f"- {x}" for x in lines) + "\n")
    return outcome["exit"]


if __name__ == "__main__":
    sys.exit(main())
