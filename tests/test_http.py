"""Tests for the HTTP client and request export (offline, via pytest-httpx)."""

from __future__ import annotations

import httpx
import pytest

from clappy.core.http import HttpError, PreparedRequest, send
from clappy.core.request import to_curl, to_httpx


def test_send_captures_response(httpx_mock) -> None:
    httpx_mock.add_response(status_code=201, json={"id": 1}, headers={"X-Test": "y"})
    req = PreparedRequest(
        "POST", "https://api.test/pets",
        headers={"Content-Type": "application/json"}, content=b'{"n":1}',
    )
    resp = send(req)
    assert resp.status_code == 201
    assert resp.ok
    assert resp.json() == {"id": 1}
    assert resp.content_type is not None and "json" in resp.content_type
    assert resp.elapsed_seconds >= 0

    sent = httpx_mock.get_request()
    assert sent.method == "POST"
    assert sent.read() == b'{"n":1}'


def test_send_sends_repeatable_query_and_headers(httpx_mock) -> None:
    httpx_mock.add_response()
    send(PreparedRequest("GET", "https://api.test/search",
                         params=[("q", "a"), ("q", "b")], headers={"X-K": "v"}))
    sent = httpx_mock.get_request()
    assert sent.url.params.get_list("q") == ["a", "b"]
    assert sent.headers["X-K"] == "v"


def test_send_wraps_transport_errors(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.ConnectError("boom"))
    with pytest.raises(HttpError):
        send(PreparedRequest("GET", "https://api.test/x"))


def test_to_curl_renders_method_headers_body_and_query() -> None:
    req = PreparedRequest(
        "POST", "https://api.test/pets", params=[("x", "1")],
        headers={"Authorization": "Bearer T", "Content-Type": "application/json"},
        content=b'{"n":1}',
    )
    curl = to_curl(req)
    assert curl.startswith("curl -X POST")
    assert "-H 'Authorization: Bearer T'" in curl
    assert "--data '{\"n\":1}'" in curl
    assert "'https://api.test/pets?x=1'" in curl


def test_to_httpx_renders_snippet() -> None:
    snippet = to_httpx(PreparedRequest("GET", "https://api.test/x", params=[("q", "a")]))
    assert "httpx.request(" in snippet
    assert "'GET'" in snippet
    assert "params=[('q', 'a')]" in snippet
