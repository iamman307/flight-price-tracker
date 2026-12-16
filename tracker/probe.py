"""Manual probe: run once by hand to answer V1–V5 in docs/PLAN.md §2.

At most 3 requests per run, no retries:
  1. the 1-adult query, 2. the 6-adult query,
  3. the return legs, using the departure_token of the cheapest flight in result 1.

The result goes to the GitHub Actions Step Summary ($GITHUB_STEP_SUMMARY) and stdout.
`price` is printed exactly as the API returned it; this script does not say
whether it is one-way, round-trip, a total or a per-person price.

Usage: python -m tracker.probe [--config config/routes.yml]
"""

from __future__ import annotations

import argparse
import os
import sys
from numbers import Real
from pathlib import Path
from typing import Any

import yaml

from tracker.client import FlightsError, SerpApiClient, is_no_results, round_trip_params

MAX_REQUESTS = 3
DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "routes.yml"


class ConfigError(Exception):
    pass


def load_route(path: Path) -> dict:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    routes = doc.get("routes") or []
    if not routes:
        raise ConfigError("routes.yml 沒有任何航線")
    route = routes[0]
    queries = route.get("queries") or []
    if len(queries) != 2 or sorted(int(q["adults"]) for q in queries) != [1, 6]:
        raise ConfigError("probe 需要剛好兩個查詢：1 人與 6 人")
    return route


def _options(data: dict, label: str) -> list[dict]:
    """best_flights + other_flights, in that order. Empty list means no results."""
    out: list[dict] = []
    for key in ("best_flights", "other_flights"):
        part = data.get(key)
        if part is None:
            continue
        if not isinstance(part, list) or not all(
            isinstance(o, dict) and isinstance(o.get("flights"), list) for o in part
        ):
            raise FlightsError(f"{label}: {key} 格式不符")
        out.extend(part)
    return out


def _cell(value: Any) -> str:
    if value is None or value == "":
        return "（無）"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _joined(segments: list[dict], key: str) -> str:
    seen: list[str] = []
    for s in segments:
        v = s.get(key)
        if v and v not in seen:
            seen.append(str(v))
    return " / ".join(seen)


def describe(option: dict) -> dict:
    segs = option["flights"]
    first = segs[0] if segs else {}
    return {
        "airline": _joined(segs, "airline"),
        "flight_number": _joined(segs, "flight_number"),
        "depart_at": (first.get("departure_airport") or {}).get("time"),
        "segments": len(segs),
        "price": option.get("price"),
    }


def cheapest(options: list[dict]) -> dict | None:
    priced = [o for o in options if isinstance(o.get("price"), Real) and not isinstance(o.get("price"), bool)]
    return min(priced, key=lambda o: o["price"]) if priced else None


def run(route: dict, client: SerpApiClient) -> tuple[list[str], int]:
    """Return (summary lines, exit code)."""
    lines = [
        f"## 機票 probe：{route['departure_id']} → {route['arrival_id']}"
        f"（{route['outbound_date']} 去、{route['return_date']} 回）",
        "",
        f"參數：type=1（來回）、stops={'1（只看直飛）' if route.get('nonstop') else '未限制'}、"
        f"currency={route['currency']}、hl={route['hl']}、gl={route['gl']}。"
        "price 欄是 API 回傳的原始值，未換算。",
        "",
    ]
    outbound_rows: list[str] = []
    insight_rows: list[str] = []
    return_lines: list[str] = []
    error = ""
    one_adult: list[dict] | None = None

    queries = sorted(route["queries"], key=lambda q: int(q["adults"]))  # 1 adult first
    try:
        for q in queries:
            qid = q["query_id"]
            data = client.search(round_trip_params(route, q["adults"]), label=qid)
            opts = _options(data, qid)
            if int(q["adults"]) == 1:
                one_adult = opts
            if not opts:
                note = "查無直飛（API 回應查無結果）" if is_no_results(data) else "查無直飛"
                outbound_rows.append(f"| {_cell(qid)} | {note} | | | | |")
            for o in opts:
                d = describe(o)
                outbound_rows.append(
                    f"| {_cell(qid)} | {_cell(d['airline'])} | {_cell(d['flight_number'])} | "
                    f"{_cell(d['depart_at'])} | {d['segments']} | {_cell(d['price'])} |"
                )
            ins = data.get("price_insights") or {}
            insight_rows.append(
                f"| {_cell(qid)} | {_cell(ins.get('price_level'))} | {_cell(ins.get('typical_price_range'))} |"
            )

        best = cheapest(one_adult or [])
        if not one_adult:
            return_lines.append("1 人查詢查無直飛，沒有 departure_token，未查回程。")
        elif best is None:
            return_lines.append("1 人結果沒有可比較的 price，無法選出最便宜航班，未查回程。")
        elif not best.get("departure_token"):
            d = describe(best)
            return_lines.append(
                f"1 人結果最便宜航班（{_cell(d['flight_number'])}）沒有 departure_token，未查回程。"
            )
        else:
            d = describe(best)
            return_lines.append(f"依據：1 人結果最便宜航班 {_cell(d['flight_number'])}（price {_cell(d['price'])}）。")
            params = dict(round_trip_params(route, 1), departure_token=best["departure_token"])
            data = client.search(params, label="return")
            ret = _options(data, "return")
            if not ret:
                return_lines.append(
                    "回程查無直飛（API 回應查無結果）。" if is_no_results(data) else "回程查無直飛。"
                )
            else:
                return_lines += ["", "| 航空 | 航班 | 出發時間 | 回程航段數 | price 原始值 |",
                                 "|---|---|---|---|---|"]
                for o in ret:
                    r = describe(o)
                    return_lines.append(
                        f"| {_cell(r['airline'])} | {_cell(r['flight_number'])} | {_cell(r['depart_at'])} | "
                        f"{r['segments']} | {_cell(r['price'])} |"
                    )
    except FlightsError as exc:
        error = str(exc)

    lines += ["### 去程航班", "", "| 查詢 | 航空 | 航班 | 去程時間 | 航段數 | price 原始值 |",
              "|---|---|---|---|---|---|", *outbound_rows, ""]
    lines += ["### 回程", "", *(return_lines or ["未查。"]), ""]
    lines += ["### Google 價格資訊", "", "| 查詢 | price_level | typical_price_range |",
              "|---|---|---|", *insight_rows, ""]
    lines.append(f"實際請求次數：{client.requests_made}")
    if error:
        lines += ["", "### 錯誤", "", error]
    return lines, (1 if error else 0)


def write_summary(lines: list[str], env: dict | None = None) -> None:
    env = os.environ if env is None else env
    text = "\n".join(lines) + "\n"
    print(text)
    path = env.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


class _Capped(SerpApiClient):
    """Refuse a 4th request even if the code above changes."""

    def search(self, params, label="query"):
        if self.requests_made >= MAX_REQUESTS:
            raise FlightsError(f"已達每次 probe 上限 {MAX_REQUESTS} 次請求")
        return super().search(params, label)


def main(argv: list[str] | None = None, env: dict | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = ap.parse_args(argv)
    try:
        route = load_route(args.config)
        client = _Capped.from_env(env, retries=0)
    except (ConfigError, FlightsError) as exc:
        write_summary(["## 機票 probe", "", "### 錯誤", "", str(exc)], env)
        return 1
    lines, code = run(route, client)
    write_summary(lines, env)
    return code


if __name__ == "__main__":
    sys.exit(main())
