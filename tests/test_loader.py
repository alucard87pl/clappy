"""Tests for reading, parsing, and validating specs."""

from __future__ import annotations

from pathlib import Path

import pytest

from clappy.core.spec import LoadedSpec, load_spec
from clappy.core.spec.errors import (
    SpecFetchError,
    SpecValidationError,
    UnsupportedSpecError,
)
from tests.conftest import PETSTORE, minimal_spec


def test_load_from_path() -> None:
    loaded = load_spec(PETSTORE)
    assert isinstance(loaded, LoadedSpec)
    assert loaded.api.title.startswith("Swagger Petstore")
    assert loaded.origin == str(PETSTORE)
    assert loaded.raw["openapi"].startswith("3.")


def test_load_from_str_path() -> None:
    loaded = load_spec(str(PETSTORE))
    assert loaded.api.operations


def test_load_from_mapping() -> None:
    loaded = load_spec(minimal_spec())
    assert loaded.api.title == "Test API"
    assert loaded.origin is None


def test_load_yaml_file(tmp_path: Path) -> None:
    yaml_doc = (
        "openapi: 3.0.0\n"
        "info:\n"
        "  title: YAML API\n"
        "  version: '2.0'\n"
        "paths: {}\n"
    )
    path = tmp_path / "spec.yaml"
    path.write_text(yaml_doc, encoding="utf-8")
    loaded = load_spec(path)
    assert loaded.api.title == "YAML API"
    assert loaded.api.version == "2.0"


def test_missing_file_raises_fetch_error() -> None:
    with pytest.raises(SpecFetchError):
        load_spec("/nonexistent/spec.json")


def test_non_mapping_document_rejected(tmp_path: Path) -> None:
    path = tmp_path / "array.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(SpecValidationError):
        load_spec(path)


def test_validation_rejects_invalid_spec() -> None:
    # Missing required ``info``/``paths`` -> the validator should reject it.
    with pytest.raises(SpecValidationError):
        load_spec({"openapi": "3.0.0"})


def test_validation_can_be_skipped() -> None:
    # Same broken doc loads when validation is off (normalize is lenient).
    loaded = load_spec({"openapi": "3.0.0", "info": {"title": "x", "version": "1"}},
                       validate=False)
    assert loaded.api.operations == ()


def test_swagger_2_loads() -> None:
    loaded = load_spec(
        {"swagger": "2.0", "info": {"title": "old", "version": "1"}, "paths": {}},
        validate=False,
    )
    assert loaded.api.spec_version == "2.0"


def test_unknown_swagger_version_is_unsupported() -> None:
    with pytest.raises(UnsupportedSpecError):
        load_spec({"swagger": "1.2", "info": {"title": "old", "version": "1"}, "paths": {}},
                  validate=False)
