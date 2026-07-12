"""Opt-in smoke tests against real public specs. Run with ``pytest -m live``.

Milestone 1 only exercises *loading* a live spec over the network; request execution
against these APIs lands with the HTTP client in milestone 2.
"""

from __future__ import annotations

import httpx
import pytest

from clappy.core.auth import BasicCredential, BearerCredential, apply
from clappy.core.http import HttpError, PreparedRequest, send
from clappy.core.spec import load_spec
from clappy.core.spec.model import SecurityScheme, SecuritySchemeType

pytestmark = pytest.mark.live

PETSTORE_URL = "https://petstore3.swagger.io/api/v3/openapi.json"
# httpbingo.org is a maintained, httpbin-compatible request/echo service.
HTTPBIN = "https://httpbingo.org"


def test_load_petstore_from_url() -> None:
    try:
        loaded = load_spec(PETSTORE_URL)
    except httpx.HTTPError as exc:  # pragma: no cover - network flakiness
        pytest.skip(f"network unavailable: {exc}")
    api = loaded.api
    assert api.spec_version.startswith("3.")
    assert api.operation("findPetsByStatus") is not None
    # The canonical Petstore declares both an apiKey and an oauth2 scheme.
    assert {"api_key", "petstore_auth"} <= set(api.security_schemes)


def _send_or_skip(request: PreparedRequest):
    try:
        resp = send(request, timeout=20)
    except HttpError as exc:  # pragma: no cover - network flakiness
        pytest.skip(f"network unavailable: {exc}")
    if resp.status_code >= 500:  # pragma: no cover - third-party outage
        pytest.skip(f"service unavailable: HTTP {resp.status_code}")
    return resp


def test_httpbin_get_roundtrip() -> None:
    resp = _send_or_skip(PreparedRequest("GET", f"{HTTPBIN}/get", params=[("x", "1")]))
    assert resp.status_code == 200
    # Echo services return the arg either as a scalar or a list depending on impl.
    assert resp.json()["args"]["x"] in ("1", ["1"])


def test_httpbin_bearer_auth() -> None:
    request = PreparedRequest("GET", f"{HTTPBIN}/bearer")
    apply(request, SecurityScheme("a", SecuritySchemeType.HTTP, scheme="bearer"),
          BearerCredential("tok123"))
    resp = _send_or_skip(request)
    assert resp.status_code == 200
    body = resp.json()
    assert body["authenticated"] is True
    assert body["token"] == "tok123"


def test_httpbin_basic_auth() -> None:
    request = PreparedRequest("GET", f"{HTTPBIN}/basic-auth/user/passwd")
    apply(request, SecurityScheme("a", SecuritySchemeType.HTTP, scheme="basic"),
          BasicCredential("user", "passwd"))
    resp = _send_or_skip(request)
    assert resp.status_code == 200
    body = resp.json()
    assert body["authenticated"] is True
    assert body["user"] == "user"


def test_cli_end_to_end_public_api(tmp_path, monkeypatch) -> None:
    """Load a real public no-auth spec and call it through the actual CLI."""
    from typer.testing import CliRunner

    from clappy.cli.main import app

    monkeypatch.setenv("CLAPPY_CONFIG_DIR", str(tmp_path / "clappy"))
    runner = CliRunner()

    spec = "https://api.apis.guru/v2/specs/apis.guru/2.2.0/openapi.json"
    loaded = runner.invoke(app, ["load", spec, "--name", "apisguru"])
    if loaded.exit_code != 0:  # pragma: no cover - network flakiness
        pytest.skip(f"could not load live spec: {loaded.output}")

    result = runner.invoke(app, ["call", "getMetrics"])
    if result.exit_code != 0 or "HTTP 5" in result.output:  # pragma: no cover
        pytest.skip(f"service unavailable: {result.output[:200]}")
    assert "HTTP 200" in result.output
