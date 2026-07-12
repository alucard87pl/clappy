"""Entry point dispatcher.

`clappy` with no arguments launches the full-screen TUI; `clappy <subcommand>`
runs the scriptable CLI. Both UIs are imported lazily so importing the package
(and the UI-free ``clappy.core``) never pulls in Textual/Typer unnecessarily.
"""

from __future__ import annotations

import sys


def main() -> None:
    argv = sys.argv[1:]
    if not argv:
        from clappy.tui.app import run as run_tui

        run_tui()
    else:
        from clappy.cli.main import app

        app()


if __name__ == "__main__":
    main()
