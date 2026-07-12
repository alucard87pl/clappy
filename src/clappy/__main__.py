"""Entry point dispatcher.

Routing rules for ``clappy <args>``:

* no arguments                → launch the TUI explorer (empty)
* a known CLI subcommand      → run the Typer CLI (e.g. ``clappy version``)
* an option (``-h``/``--x``)  → run the Typer CLI (so its help/flags work)
* a spec-looking token        → launch the TUI *preloaded* with that spec
  (a URL, a path, or a ``.json``/``.yaml`` file — e.g. ``clappy ./api.yaml``)
* anything else               → fall through to the CLI (which reports the
  unknown command cleanly)

Both UIs are imported lazily so importing the package (and the UI-free
``clappy.core``) never pulls in Textual/Typer unnecessarily.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SPEC_SUFFIXES = (".json", ".yaml", ".yml")


def _looks_like_spec(token: str) -> bool:
    """Heuristic: does this argument look like an OpenAPI spec source?"""
    return (
        token.startswith(("http://", "https://"))
        or "/" in token
        or "\\" in token
        or token.endswith(_SPEC_SUFFIXES)
        or Path(token).exists()
    )


def _route(argv: list[str]) -> tuple[str, str | None]:
    """Decide where ``argv`` goes: ``("tui", spec_or_none)`` or ``("cli", None)``."""
    if not argv:
        return ("tui", None)
    first = argv[0]
    if first.startswith("-"):
        return ("cli", None)
    from clappy.cli.main import command_names

    if first in command_names():
        return ("cli", None)
    if _looks_like_spec(first):
        return ("tui", first)
    return ("cli", None)


def main() -> None:
    target, spec = _route(sys.argv[1:])
    if target == "tui":
        from clappy.tui.app import run as run_tui

        run_tui(spec)
    else:
        from clappy.cli.main import app

        app()


if __name__ == "__main__":
    main()
