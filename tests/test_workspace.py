"""Tests for the on-disk workspace (config, spec cache, active spec, auth metadata)."""

from __future__ import annotations

from pathlib import Path

import pytest

from clappy.core.spec import load_spec
from clappy.core.workspace import (
    Workspace,
    WorkspaceError,
    absolute_base_url,
    slugify,
)
from tests.conftest import PETSTORE


def ws(tmp_path: Path) -> Workspace:
    return Workspace(root=tmp_path / "clappy")


def test_save_and_load_active(tmp_path: Path) -> None:
    workspace = ws(tmp_path)
    name = workspace.save(load_spec(PETSTORE), name="petstore")
    assert name == "petstore"
    assert workspace.active_name() == "petstore"

    loaded = workspace.load()  # active
    assert loaded.api.title.startswith("Swagger Petstore")
    assert loaded.origin == str(PETSTORE)
    assert len(loaded.api.operations) == 19


def test_load_unknown_spec_raises(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceError):
        ws(tmp_path).load("nope")


def test_load_without_active_raises(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceError):
        ws(tmp_path).load()


def test_list_and_set_active(tmp_path: Path) -> None:
    workspace = ws(tmp_path)
    workspace.save(load_spec(PETSTORE), name="a")
    workspace.save(load_spec(PETSTORE), name="b")  # b becomes active
    active = {ref.name: ref.active for ref in workspace.list_specs()}
    assert active == {"a": False, "b": True}

    workspace.set_active("a")
    assert workspace.active_name() == "a"
    with pytest.raises(WorkspaceError):
        workspace.set_active("missing")


def test_server_override_roundtrip(tmp_path: Path) -> None:
    workspace = ws(tmp_path)
    workspace.save(load_spec(PETSTORE), name="p")
    assert workspace.get_server("p") is None
    workspace.set_server("p", "https://x/v3")
    assert workspace.get_server("p") == "https://x/v3"
    workspace.set_server("p", None)
    assert workspace.get_server("p") is None


def test_auth_metadata_roundtrip(tmp_path: Path) -> None:
    workspace = ws(tmp_path)
    workspace.save(load_spec(PETSTORE), name="p")
    workspace.record_auth("p", "api_key", "apiKey")
    assert workspace.list_auth("p") == {"api_key": "apiKey"}
    workspace.remove_auth("p", "api_key")
    assert workspace.list_auth("p") == {}


def test_config_survives_reopen(tmp_path: Path) -> None:
    ws(tmp_path).save(load_spec(PETSTORE), name="petstore")
    # A fresh Workspace over the same root reads the persisted state.
    assert ws(tmp_path).active_name() == "petstore"


def test_slugify() -> None:
    assert slugify("Swagger Petstore - OpenAPI 3.0") == "swagger-petstore-openapi-3-0"
    assert slugify("!!!") == "spec"


def test_absolute_base_url() -> None:
    assert absolute_base_url("https://x/v3", None) == "https://x/v3"
    assert absolute_base_url("/api/v3", "https://host.tld/openapi.json") == "https://host.tld/api/v3"
    with pytest.raises(WorkspaceError):
        absolute_base_url("/api/v3", "local/file.json")
