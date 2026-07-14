"""Shared test fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from clappy.core.spec import LoadedSpec, load_spec

FIXTURES = Path(__file__).parent / "fixtures"
PETSTORE = FIXTURES / "petstore.json"
PETSTORE_V2 = FIXTURES / "petstore_v2.json"


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point config/history/spec-cache at a per-test temp dir, never the real ~/.config."""
    monkeypatch.setenv("CLAPPY_CONFIG_DIR", str(tmp_path / "clappy-config"))


@pytest.fixture(scope="session")
def petstore_raw() -> dict[str, Any]:
    return json.loads(PETSTORE.read_text(encoding="utf-8"))


@pytest.fixture
def petstore() -> LoadedSpec:
    return load_spec(PETSTORE)


@pytest.fixture
def petstore_v2() -> LoadedSpec:
    return load_spec(PETSTORE_V2)


def minimal_swagger2(**overrides: Any) -> dict[str, Any]:
    """A minimal valid Swagger 2.0 document, shallow-merged with ``overrides``."""
    spec: dict[str, Any] = {
        "swagger": "2.0",
        "info": {"title": "Test API v2", "version": "1.0.0"},
        "paths": {},
    }
    spec.update(overrides)
    return spec


def minimal_spec(**overrides: Any) -> dict[str, Any]:
    """A minimal valid OpenAPI 3.0 document, shallow-merged with ``overrides``."""
    spec: dict[str, Any] = {
        "openapi": "3.0.0",
        "info": {"title": "Test API", "version": "1.0.0"},
        "paths": {},
    }
    spec.update(overrides)
    return spec
