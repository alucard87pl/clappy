"""Tests for the entry-point router in ``clappy.__main__``."""

from __future__ import annotations

from clappy.__main__ import _looks_like_spec, _route


def test_no_args_opens_tui() -> None:
    assert _route([]) == ("tui", None)


def test_known_subcommand_uses_cli() -> None:
    assert _route(["version"]) == ("cli", None)


def test_options_use_cli() -> None:
    assert _route(["--help"]) == ("cli", None)
    assert _route(["-h"]) == ("cli", None)


def test_spec_url_opens_tui_preloaded() -> None:
    url = "https://petstore3.swagger.io/api/v3/openapi.json"
    assert _route([url]) == ("tui", url)


def test_spec_path_opens_tui_preloaded() -> None:
    assert _route(["./specs/api.yaml"]) == ("tui", "./specs/api.yaml")


def test_unknown_nonspec_token_falls_through_to_cli() -> None:
    # A typo'd command name is not spec-looking -> CLI reports it cleanly.
    assert _route(["lst"]) == ("cli", None)


def test_looks_like_spec_heuristics(tmp_path) -> None:
    assert _looks_like_spec("https://x/openapi.json")
    assert _looks_like_spec("dir/api.yaml")
    assert _looks_like_spec("api.yml")
    assert not _looks_like_spec("version")
    existing = tmp_path / "spec.json"
    existing.write_text("{}", encoding="utf-8")
    assert _looks_like_spec(str(existing))
