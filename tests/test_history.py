"""Tests for the request/response history store."""

from __future__ import annotations

from pathlib import Path

from clappy.core.history import HistoryStore, entry_from, sensitive_keys
from clappy.core.http import HttpResponse, PreparedRequest
from clappy.core.spec import LoadedSpec


def _response() -> HttpResponse:
    return HttpResponse(
        status_code=200, reason_phrase="OK",
        headers=[("content-type", "application/json")], content=b'{"ok": true}',
        elapsed_seconds=0.12, url="https://api.test/y",
    )


def test_record_and_recent(tmp_path: Path) -> None:
    store = HistoryStore(root=tmp_path)
    request = PreparedRequest("GET", "https://api.test/y")
    store.record("api", entry_from("getY", request, _response()))
    store.record("api", entry_from("getY", request, _response()))
    entries = store.recent("api")
    assert len(entries) == 2
    assert entries[0].operation_id == "getY"
    assert entries[0].status == 200


def test_recent_is_newest_first_and_limited(tmp_path: Path) -> None:
    store = HistoryStore(root=tmp_path)
    for i in range(5):
        request = PreparedRequest("GET", f"https://x/{i}")
        store.record("api", entry_from(f"op{i}", request, _response()))
    assert [e.operation_id for e in store.recent("api", limit=3)] == ["op4", "op3", "op2"]


def test_clear(tmp_path: Path) -> None:
    store = HistoryStore(root=tmp_path)
    store.record("api", entry_from("g", PreparedRequest("GET", "https://x"), _response()))
    store.clear("api")
    assert store.recent("api") == []


def test_recent_for_unknown_spec_is_empty(tmp_path: Path) -> None:
    assert HistoryStore(root=tmp_path).recent("nope") == []


def test_credentials_are_redacted() -> None:
    request = PreparedRequest(
        "GET", "https://api.test/y",
        params=[("api_key", "SEKRIT"), ("q", "1")],
        headers={"Authorization": "Bearer TOK", "X-Api-Key": "KEY", "X-Other": "ok"},
    )
    entry = entry_from(
        "g", request, _response(),
        sensitive_headers=frozenset({"x-api-key"}), sensitive_params=frozenset({"api_key"}),
    )
    headers = entry.request["headers"]
    assert headers["Authorization"] == "***redacted***"  # always redacted
    assert headers["X-Api-Key"] == "***redacted***"       # from sensitive set
    assert headers["X-Other"] == "ok"
    params = dict(entry.request["params"])
    assert params["api_key"] == "***redacted***"
    assert params["q"] == "1"


def test_as_response_roundtrips() -> None:
    entry = entry_from("g", PreparedRequest("GET", "https://api.test/y"), _response())
    reconstructed = entry.as_response()
    assert reconstructed.status_code == 200
    assert reconstructed.json() == {"ok": True}
    assert reconstructed.content_type == "application/json"


def test_sensitive_keys_from_petstore(petstore: LoadedSpec) -> None:
    headers, _params = sensitive_keys(petstore.api)
    # Petstore's api_key is an apiKey in the header named "api_key".
    assert "api_key" in headers
    assert "authorization" in headers
