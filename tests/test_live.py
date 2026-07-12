"""Opt-in smoke tests against real public specs. Run with ``pytest -m live``.

Milestone 1 only exercises *loading* a live spec over the network; request execution
against these APIs lands with the HTTP client in milestone 2.
"""

from __future__ import annotations

import httpx
import pytest

from clappy.core.spec import load_spec

pytestmark = pytest.mark.live

PETSTORE_URL = "https://petstore3.swagger.io/api/v3/openapi.json"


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
