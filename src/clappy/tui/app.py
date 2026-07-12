"""The clappy Textual application.

Milestone-2.5 scope: a **read-only explorer**. Load a spec, browse operations grouped by
tag, and inspect each operation's parameters, request body, responses, and security. Firing
live requests ("Send") arrives with the HTTP client + auth in milestone 2 — this app is
built directly on the existing ``clappy.core.spec`` so that addition slots in without
rework.
"""

from __future__ import annotations

import asyncio

from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Footer, Header, Input, Static, Tree

from clappy.core.spec import LoadedSpec, load_spec
from clappy.core.spec.errors import SpecError
from clappy.core.spec.model import Operation
from clappy.tui.render import render_operation

# Prefilled so you can launch `clappy` and just press Enter to explore something real.
DEFAULT_SPEC = "https://petstore3.swagger.io/api/v3/openapi.json"

_PLACEHOLDER = "OpenAPI 3.x spec URL or file path — press Enter to load"
_WELCOME = (
    "Load a spec above (the field is prefilled with the Swagger Petstore — just press "
    "Enter),\nthen pick an operation on the left to inspect it.\n\n"
    "Sending live requests is coming in a later milestone."
)


class ClappyApp(App[None]):
    """Browse any OpenAPI 3.x spec from the terminal."""

    TITLE = "clappy"
    SUB_TITLE = "OpenAPI 3.x explorer"

    CSS = """
    #loadbar { height: 3; padding: 0 1; }
    #source { width: 1fr; }
    #body { height: 1fr; }
    #endpoints { width: 46; border-right: solid $panel; }
    #detailwrap { width: 1fr; }
    #detail { padding: 1 2; }
    """

    BINDINGS = [
        ("l", "focus_source", "Load spec"),
        ("r", "reload", "Reload"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.loaded: LoadedSpec | None = None
        self.current_operation: Operation | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="loadbar"):
            yield Input(value=DEFAULT_SPEC, placeholder=_PLACEHOLDER, id="source")
        with Horizontal(id="body"):
            yield Tree("No spec loaded", id="endpoints")
            yield VerticalScroll(Static(_WELCOME, id="detail"), id="detailwrap")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#source", Input).focus()

    # -- actions -----------------------------------------------------------

    def action_focus_source(self) -> None:
        self.query_one("#source", Input).focus()

    async def action_reload(self) -> None:
        await self._load(self.query_one("#source", Input).value)

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        await self._load(event.value)

    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        operation = event.node.data
        if isinstance(operation, Operation):
            self.current_operation = operation
            resolver = self.loaded.resolver if self.loaded is not None else None
            self.query_one("#detail", Static).update(render_operation(operation, resolver))

    # -- loading -----------------------------------------------------------

    async def _load(self, source: str) -> None:
        source = source.strip()
        if not source:
            return
        try:
            # load_spec may do blocking network/file I/O — keep the UI responsive.
            loaded = await asyncio.to_thread(load_spec, source)
        except SpecError as exc:
            self.notify(str(exc), title="Could not load spec", severity="error", timeout=8)
            return
        self.loaded = loaded
        self._populate_tree()
        api = loaded.api
        self.notify(f"Loaded “{api.title}” — {len(api.operations)} operations")

    def _populate_tree(self) -> None:
        assert self.loaded is not None
        api = self.loaded.api
        tree = self.query_one("#endpoints", Tree)
        tree.clear()
        tree.root.set_label(f"{api.title}  ·  {len(api.operations)} ops")
        for tag, operations in sorted(api.by_tag().items()):
            tag_node = tree.root.add(f"{tag}  ({len(operations)})", expand=True)
            for operation in sorted(operations, key=lambda op: op.path):
                tag_node.add_leaf(operation.label, data=operation)
        tree.root.expand()


def run() -> None:
    ClappyApp().run()
