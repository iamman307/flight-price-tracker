"""Parse one SerpApi Google Flights round-trip answer into nonstop outbound flights.

Kept apart from client.py so the data source can be swapped (docs/PLAN.md §10).

Facts confirmed on 2026-12-16 (probe plus the owner checking the Google Flights page, PLAN §2):
- `price` is the round-trip total for all passengers (adults=6 → 6-person total): price_basis "total".
- TWD and zh-TW work. Outbound nonstop carriers: IT, BR, CI, JX. Return nonstop seen only for IT.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from numbers import Real
from typing import Any

from tracker.client import is_no_results

STATUS_OK = "ok"
STATUS_NO_NONSTOP = "no_nonstop"
PRICE_BASES = ("total", "per_person")
INSIGHT_KEYS = ("lowest_price", "price_level", "typical_price_range", "price_history")


class ParseError(Exception):
    """The answer does not have the shape we expect. The run fails and price data stays untouched."""


@dataclass(frozen=True)
class Flight:
    airline: str
    flight_number: str
    depart_at: str
    arrive_at: str
    price_raw: int


@dataclass
class QueryResult:
    query_id: str
    adults: int
    status: str
    flights: list[Flight] = field(default_factory=list)
    insights: dict | None = None
    notes: list[str] = field(default_factory=list)  # skipped options, for the log

    def as_dict(self) -> dict:
        return asdict(self)


def per_person(price_raw: int | None, adults: int, basis: str | None) -> int | None:
    """Per-person price, rounded half up to a whole number (四捨五入).

    basis "total": price_raw ÷ adults. basis "per_person": price_raw as is.
    Unknown or empty basis: None (PLAN §2: not confirmed, never guess).
    """
    if price_raw is None or basis not in PRICE_BASES:
        return None
    if basis == "per_person":
        return int(price_raw)
    if adults < 1:
        raise ValueError("adults must be >= 1")
    return int((Decimal(int(price_raw)) / Decimal(int(adults))).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _obj(value: Any, what: str, label: str) -> dict:
    """A nested field that must be a JSON object. Anything else is a format error, never AttributeError."""
    if not isinstance(value, dict):
        raise ParseError(f"{label}: {what} 不是物件")
    return value


def _text(value: Any, what: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ParseError(f"{label}: 航段缺少 {what}")
    return value.strip()


def _price(value: Any, label: str) -> int | None:
    """None when the option has no price; ParseError when the price is not a positive whole number."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ParseError(f"{label}: price 不是數字")
    if value <= 0 or int(value) != value:
        raise ParseError(f"{label}: price 不是正整數")
    return int(value)


def _insights(data: dict) -> dict | None:
    raw = data.get("price_insights")
    if raw is None:
        return None  # missing price_insights is not a failure
    if not isinstance(raw, dict):
        raise ParseError("price_insights 不是物件")
    return {k: raw.get(k) for k in INSIGHT_KEYS}


def parse(data: Any, query_id: str, adults: int) -> QueryResult:
    """One row per nonstop outbound flight (best_flights + other_flights)."""
    label = query_id
    if not isinstance(data, dict):
        raise ParseError(f"{label}: 回應不是 JSON 物件")
    if data.get("search_metadata") is not None:
        _obj(data["search_metadata"], "search_metadata", label)
    result = QueryResult(query_id=query_id, adults=int(adults), status=STATUS_NO_NONSTOP,
                         insights=_insights(data))
    if is_no_results(data):
        result.notes.append("API 回應查無結果")
        return result
    if "best_flights" not in data and "other_flights" not in data:
        raise ParseError(f"{label}: 回應沒有 best_flights 也沒有 other_flights")

    unpriced = 0
    kept: dict[str, Flight] = {}  # flight_number -> the lowest-priced option seen
    for key in ("best_flights", "other_flights"):
        part = data.get(key)
        if part is None:
            continue
        if not isinstance(part, list):
            raise ParseError(f"{label}: {key} 格式不符")
        for opt in part:
            if not isinstance(opt, dict) or not isinstance(opt.get("flights"), list) or not opt["flights"]:
                raise ParseError(f"{label}: {key} 格式不符")
            segs = opt["flights"]
            if not all(isinstance(s, dict) for s in segs):
                raise ParseError(f"{label}: {key} 航段格式不符")
            if len(segs) != 1:
                result.notes.append(f"略過非直飛選項（{len(segs)} 段）")
                continue
            seg = segs[0]
            number = _text(seg.get("flight_number"), "flight_number", label)
            dep = _obj(seg.get("departure_airport"), "departure_airport", label)
            arr = _obj(seg.get("arrival_airport"), "arrival_airport", label)
            airline = _text(seg.get("airline"), "airline", label)
            depart_at = _text(dep.get("time"), "出發時間", label)
            arrive_at = _text(arr.get("time"), "抵達時間", label)
            price = _price(opt.get("price"), label)
            if price is None:
                unpriced += 1
                result.notes.append(f"略過沒有價格的航班 {number}")
                continue
            flight = Flight(airline=airline, flight_number=number, depart_at=depart_at,
                            arrive_at=arrive_at, price_raw=price)
            old = kept.get(number)
            if old is None:
                kept[number] = flight
            elif price < old.price_raw:
                kept[number] = flight
                result.notes.append(f"航班 {number} 重複出現，保留較低價 {price}（捨棄 {old.price_raw}）")
            else:
                result.notes.append(f"航班 {number} 重複出現，保留較低價 {old.price_raw}（捨棄 {price}）")
    result.flights = list(kept.values())

    if not result.flights and unpriced:
        raise ParseError(f"{label}: 有直飛航班但都沒有價格")
    if result.flights:
        result.status = STATUS_OK
        result.flights.sort(key=lambda f: (f.price_raw, f.depart_at, f.flight_number))
    return result
