"""Tests for the read-only TUI explorer."""

from __future__ import annotations

from rich.console import Group
from textual.widgets import Tree

from clappy.core.spec import load_spec
from clappy.core.spec.model import Operation
from clappy.tui.app import ClappyApp
from clappy.tui.render import render_operation, schema_type
from tests.conftest import PETSTORE


def test_schema_type_labels() -> None:
    assert schema_type({"type": "string"}) == "string"
    assert schema_type({"type": "array", "items": {"type": "integer"}}) == "array[integer]"
    assert schema_type({"$ref": "#/components/schemas/Pet"}) == "Pet"
    assert schema_type({"enum": ["a", "b"]}) == "enum"
    assert schema_type(None) == ""


def test_render_operation_is_a_group() -> None:
    api = load_spec(PETSTORE).api
    op = api.operation("addPet")
    assert op is not None
    rendered = render_operation(op, None)
    assert isinstance(rendered, Group)


async def test_tui_loads_and_browses() -> None:
    app = ClappyApp()
    async with app.run_test() as pilot:
        # Load the fixture offline (deterministic; no network).
        await app._load(str(PETSTORE))
        await pilot.pause()

        tree = app.query_one("#endpoints", Tree)
        # Tag groups appear under the root...
        tag_labels = {str(node.label) for node in tree.root.children}
        assert any(label.startswith("pet") for label in tag_labels)

        # ...and each tag has operation leaves carrying an Operation in node.data.
        first_tag = tree.root.children[0]
        op_leaf = first_tag.children[0]
        assert isinstance(op_leaf.data, Operation)

        # Selecting an operation records it and renders its detail without error.
        assert app.current_operation is None
        app.on_tree_node_selected(Tree.NodeSelected(op_leaf))
        await pilot.pause()
        assert app.current_operation is op_leaf.data
        assert isinstance(render_operation(op_leaf.data, app.loaded.resolver), Group)


async def test_tui_reports_bad_spec_without_crashing() -> None:
    app = ClappyApp()
    async with app.run_test() as pilot:
        await app._load("/nonexistent/spec.json")
        await pilot.pause()
        # No spec loaded, tree stays empty, app is still alive.
        assert app.loaded is None
        assert len(app.query_one("#endpoints", Tree).root.children) == 0
