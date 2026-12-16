"""SerpApi Google Flights client.

Rules (AGENTS.md):
- The key comes only from the SERPAPI_KEY environment variable.
- SerpApi takes the key as a URL parameter, so request URLs are never logged,
  and exception messages never carry the key or a URL.
- Only the parameters in docs/PLAN.md §1 are sent.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable

import requests

ENDPOINT = "https://serpapi.com/search"  # never printed; requests are logged by query_id only
TIMEOUT_SECONDS = 60
DEFAULT_RETRIES = 1
ENV_KEY = "SERPAPI_KEY"

NO_RESULTS_MARKER = "hasn't returned any results"

_URL_RE = re.compile(r"\b(?:https?|wss?)://\S+", re.IGNORECASE)


class FlightsError(Exception):
    """Any failure talking to SerpApi. The message is always sanitized."""


class MissingKeyError(FlightsError):
    pass


class APIError(FlightsError):
    """SerpApi answered, but with an error, a bad status code or an unexpected format."""


class RequestFailed(FlightsError):
    """Timeout or connection failure after all retries."""


def sanitize(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Remove every URL and every given secret from text."""
    out = _URL_RE.sub("<url>", str(text))
    for s in secrets:
        if s:
            out = out.replace(s, "<redacted>")
    return out


def is_no_results(data: Any) -> bool:
    """SerpApi's "no results" answer: status Success plus an error that says so.

    Only this exact case counts as "no nonstop flights"; any other error is an API error.
    (The HTTP 200 part is checked by the caller.)
    """
    if not isinstance(data, dict):
        return False
    error = data.get("error")
    status = (data.get("search_metadata") or {}).get("status")
    return status == "Success" and isinstance(error, str) and NO_RESULTS_MARKER in error


def round_trip_params(route: dict, adults: int) -> dict[str, Any]:
    """Request parameters from docs/PLAN.md §1 for one query (key not included)."""
    params: dict[str, Any] = {
        "engine": "google_flights",
        "departure_id": route["departure_id"],
        "arrival_id": route["arrival_id"],
        "outbound_date": str(route["outbound_date"]),
        "return_date": str(route["return_date"]),
        "type": 1,  # round trip
        "adults": int(adults),
        "currency": route["currency"],
        "hl": route["hl"],
        "gl": route["gl"],
    }
    if route.get("nonstop"):
        params["stops"] = 1  # nonstop only
    return params


@dataclass
class SerpApiClient:
    api_key: str = field(repr=False)
    retries: int = DEFAULT_RETRIES
    timeout: float = TIMEOUT_SECONDS
    get: Callable[..., Any] | None = None  # injectable for tests; None = requests.get
    requests_made: int = 0  # every HTTP attempt, retries included

    def __post_init__(self) -> None:
        if not self.api_key:
            raise MissingKeyError(f"請先設定環境變數 {ENV_KEY}")
        if self.retries < 0:
            raise ValueError("retries must be >= 0")

    @classmethod
    def from_env(cls, env: dict | None = None, **kwargs) -> "SerpApiClient":
        env = os.environ if env is None else env
        return cls(api_key=env.get(ENV_KEY, "").strip(), **kwargs)

    def _clean(self, text: str) -> str:
        return sanitize(text, (self.api_key,))

    def search(self, params: dict[str, Any], label: str = "query") -> dict:
        """One search. Retries only timeouts, connection errors and HTTP 5xx."""
        if "api_key" in params:
            raise ValueError("pass the key through the client, not params")
        full = dict(params, api_key=self.api_key)
        last = ""
        for _ in range(self.retries + 1):
            self.requests_made += 1
            try:
                resp = (self.get or requests.get)(ENDPOINT, params=full, timeout=self.timeout)
            except requests.Timeout:
                last = f"{label}: 逾時（{self.timeout:g} 秒）"
                continue
            except requests.RequestException as exc:
                # str(exc) may contain the request URL with the key: never use it
                last = f"{label}: 連線失敗（{type(exc).__name__}）"
                continue
            if 500 <= resp.status_code < 600:
                last = f"{label}: HTTP {resp.status_code}"
                continue
            return self._parse(resp, label)
        raise RequestFailed(self._clean(f"{last}，共嘗試 {self.retries + 1} 次"))

    def _parse(self, resp: Any, label: str) -> dict:
        try:
            data = resp.json()
        except ValueError:
            data = None
        if resp.status_code != 200:
            detail = data.get("error") if isinstance(data, dict) else None
            msg = f"{label}: HTTP {resp.status_code}"
            raise APIError(self._clean(f"{msg}：{detail}" if detail else msg))
        if not isinstance(data, dict):
            raise APIError(f"{label}: 回應不是 JSON 物件")
        if is_no_results(data):
            return data  # a valid "no results" answer, not an error
        if data.get("error"):
            raise APIError(self._clean(f"{label}: API 回傳 error：{data['error']}"))
        status = (data.get("search_metadata") or {}).get("status")
        if status is not None and status != "Success":
            raise APIError(self._clean(f"{label}: search_metadata.status = {status}"))
        return data
