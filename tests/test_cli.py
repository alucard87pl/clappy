"""Tests for the Typer CLI, driven with Typer's CliRunner over a temp workspace."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from clappy.cli.main import app
from tests.conftest import PETSTORE

runner = CliRunner()


@pytest.fixture
def workspace_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the CLI at an isolated config dir and load the Petstore fixture."""
    root = tmp_path / "clappy"
    monkeypatch.setenv("CLAPPY_CONFIG_DIR", str(root))
    result = runner.invoke(app, ["load", str(PETSTORE), "--name", "petstore"])
    assert result.exit_code == 0, result.output
    assert "19 operations" in result.output
    return root


@pytest.fixture
def memory_keyring(monkeypatch: pytest.MonkeyPatch) -> dict:
    mem: dict[tuple[str, str], str] = {}
    monkeypatch.setattr("clappy.core.auth.store.keyring.set_password",
                        lambda s, u, p: mem.__setitem__((s, u), p))
    monkeypatch.setattr("clappy.core.auth.store.keyring.get_password",
                        lambda s, u: mem.get((s, u)))
    monkeypatch.setattr("clappy.core.auth.store.keyring.delete_password",
                        lambda s, u: mem.pop((s, u), None))
    return mem


def test_ls(workspace_env: Path) -> None:
    result = runner.invoke(app, ["ls", "--tag", "store"])
    assert result.exit_code == 0
    assert "getInventory" in result.output
    assert "4 operations" in result.output


def test_show(workspace_env: Path) -> None:
    result = runner.invoke(app, ["show", "getPetById"])
    assert result.exit_code == 0
    assert "getPetById" in result.output
    assert "GET" in result.output


def test_export_curl_requires_server_for_relative(workspace_env: Path) -> None:
    # Petstore's server is relative and the fixture origin is a file path.
    result = runner.invoke(app, ["export", "getPetById", "--param", "petId=7", "--no-auth"])
    assert result.exit_code == 1
    assert "relative" in result.output


def test_export_curl_with_server(workspace_env: Path) -> None:
    result = runner.invoke(app, [
        "export", "getPetById", "--param", "petId=7",
        "--server", "https://api.test/v3", "--as", "curl", "--no-auth",
    ])
    assert result.exit_code == 0
    assert "curl -X GET https://api.test/v3/pet/7" in result.output


def test_call_sends_request(workspace_env: Path, httpx_mock) -> None:
    httpx_mock.add_response(json={"id": 7, "name": "doggie"},
                            headers={"Content-Type": "application/json"})
    result = runner.invoke(app, [
        "call", "getPetById", "--param", "petId=7",
        "--server", "https://api.test/v3", "--no-auth",
    ])
    assert result.exit_code == 0, result.output
    assert "HTTP 200" in result.output
    assert "doggie" in result.output
    sent = httpx_mock.get_request()
    assert str(sent.url) == "https://api.test/v3/pet/7"


def test_unknown_operation_errors(workspace_env: Path) -> None:
    result = runner.invoke(app, ["show", "nope"])
    assert result.exit_code == 1
    assert "No operation" in result.output


def test_auth_set_list_rm(workspace_env: Path, memory_keyring: dict) -> None:
    set_result = runner.invoke(app, ["auth", "set", "api_key"], input="secret-key\n")
    assert set_result.exit_code == 0, set_result.output

    list_result = runner.invoke(app, ["auth", "list"])
    assert "api_key" in list_result.output

    rm_result = runner.invoke(app, ["auth", "rm", "api_key"])
    assert rm_result.exit_code == 0
    assert "api_key" not in runner.invoke(app, ["auth", "list"]).output


def test_history_records_lists_shows_and_clears(workspace_env: Path, httpx_mock) -> None:
    httpx_mock.add_response(json={"id": 7}, headers={"Content-Type": "application/json"})
    call = runner.invoke(app, [
        "call", "getPetById", "--param", "petId=7", "--server", "https://api.test/v3", "--no-auth",
    ])
    assert call.exit_code == 0, call.output

    listing = runner.invoke(app, ["history"])
    assert listing.exit_code == 0
    assert "getPetById" in listing.output

    detail = runner.invoke(app, ["history", "1"])
    assert detail.exit_code == 0
    assert "HTTP 200" in detail.output

    assert runner.invoke(app, ["history", "--clear"]).exit_code == 0
    assert "No history" in runner.invoke(app, ["history"]).output


def test_call_save_writes_response_body(workspace_env: Path, tmp_path: Path, httpx_mock) -> None:
    out = tmp_path / "resp.json"
    httpx_mock.add_response(json={"id": 7}, headers={"Content-Type": "application/json"})
    result = runner.invoke(app, [
        "call", "getPetById", "--param", "petId=7", "--server", "https://api.test/v3",
        "--no-auth", "--save", str(out),
    ])
    assert result.exit_code == 0, result.output
    assert '"id"' in out.read_text(encoding="utf-8")
    assert "Saved" in result.output


def test_call_signs_with_stored_apikey(
    workspace_env: Path, memory_keyring: dict, httpx_mock
) -> None:
    runner.invoke(app, ["auth", "set", "api_key"], input="secret-key\n")
    httpx_mock.add_response(json={"id": 7}, headers={"Content-Type": "application/json"})
    result = runner.invoke(app, [
        "call", "getPetById", "--param", "petId=7", "--server", "https://api.test/v3",
    ])
    assert result.exit_code == 0, result.output
    sent = httpx_mock.get_request()
    # The api_key alternative is satisfied and injected as a header.
    assert sent.headers["api_key"] == "secret-key"
