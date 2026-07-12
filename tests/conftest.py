"""Shared test fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from clappy.core.spec import LoadedSpec, load_spec

FIXTURES = Path(__file__).parent / "fixtures"
PETSTORE = FIXTURES / "petstore.json"


@pytest.fixture(scope="session")
def petstore_raw() -> dict[str, Any]:
    return json.loads(PETSTORE.read_text(encoding="utf-8"))


@pytest.fixture
def petstore() -> LoadedSpec:
    return load_spec(PETSTORE)


def minimal_spec(**overrides: Any) -> dict[str, Any]:
    """A minimal valid OpenAPI 3.0 document, shallow-merged with ``overrides``."""
    spec: dict[str, Any] = {
        "openapi": "3.0.0",
        "info": {"title": "Test API", "version": "1.0.0"},
        "paths": {},
    }
    spec.update(overrides)
    return spec
