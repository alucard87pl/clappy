"""Golden-image snapshot tests for the TUI (pytest-textual-snapshot).

Baselines live under ``tests/__snapshots__`` and are regenerated with
``uv run pytest tests/test_snapshots.py --snapshot-update``. They render the local Petstore
fixture, so they are deterministic and offline.
"""

from __future__ import annotations

from textual.widgets import TabbedContent

from clappy.tui.app import ClappyApp
from tests.conftest import PETSTORE

_SIZE = (120, 40)


async def _load_explorer(pilot) -> None:
    await pilot.app._load(str(PETSTORE))
    await pilot.pause()


async def _open_request_form(pilot) -> None:
    app = pilot.app
    await app._load(str(PETSTORE))
    await pilot.pause()
    await app._show_operation(app.loaded.api.operation("getPetById"))
    app.query_one("#tabs", TabbedContent).active = "tab-request"
    await pilot.pause()


def test_snapshot_explorer(snap_compare) -> None:
    assert snap_compare(ClappyApp(), terminal_size=_SIZE, run_before=_load_explorer)


def test_snapshot_request_form(snap_compare) -> None:
    assert snap_compare(ClappyApp(), terminal_size=_SIZE, run_before=_open_request_form)
