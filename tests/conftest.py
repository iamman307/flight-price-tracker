"""Shared test setup. Tests never reach the network (AGENTS.md)."""

import socket

import pytest

FAKE_KEY = "fake-key-0123456789abcdef"  # made up; not a real key


class NetworkBlocked(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise NetworkBlocked("tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None):
        self.status_code = status_code
        self._payload = payload
        self._text = text

    def json(self):
        if self._text is not None:
            raise ValueError("not json")
        return self._payload


class FakeGet:
    """Stands in for requests.get. `handler(params)` returns a FakeResponse or raises."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def __call__(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {}), "timeout": timeout})
        return self.handler(dict(params or {}))


def segment(airline, number, dep_time, arr_time="2027-05-13 17:15"):
    """A made-up flight segment in the SerpApi Google Flights shape."""
    return {
        "departure_airport": {"id": "TPE", "time": dep_time},
        "arrival_airport": {"id": "DAD", "time": arr_time},
        "airline": airline,
        "flight_number": number,
    }


def option(price, segments, token=None):
    o = {"flights": segments, "price": price, "type": "Round trip"}
    if token:
        o["departure_token"] = token
    return o
