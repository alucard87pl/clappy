"""Tests for the TUI explorer + send flow."""

from __future__ import annotations

from rich.console import Group
from textual.widgets import Input, Tree

from clappy.core.spec import load_spec
from clappy.core.spec.model import Operation
from clappy.tui.app import ClappyApp
from clappy.tui.render import render_operation, schema_type
from tests.conftest import PETSTORE


def _leaf_labels(tree: Tree) -> list[str]:
    return [str(leaf.label) for tag in tree.root.children for leaf in tag.children]


def _find_leaf(tree: Tree, label: str):
    for tag in tree.root.children:
        for leaf in tag.children:
            if str(leaf.label) == label:
                return leaf
    raise AssertionError(f"leaf {label!r} not found")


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
        await app.on_tree_node_selected(Tree.NodeSelected(op_leaf))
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


async def test_tui_filter_narrows_the_tree() -> None:
    app = ClappyApp()
    async with app.run_test() as pilot:
        await app._load(str(PETSTORE))
        await pilot.pause()
        tree = app.query_one("#endpoints", Tree)
        assert len(_leaf_labels(tree)) == 19

        # Typing in the filter box narrows the tree live.
        filter_box = app.query_one("#filter", Input)
        app.on_input_changed(Input.Changed(filter_box, "findByStatus"))
        await pilot.pause()
        assert _leaf_labels(tree) == ["GET /pet/findByStatus"]

        # Clearing the filter restores everything.
        app.on_input_changed(Input.Changed(filter_box, ""))
        await pilot.pause()
        assert len(_leaf_labels(tree)) == 19


async def test_tui_filter_matches_by_tag() -> None:
    app = ClappyApp()
    async with app.run_test() as pilot:
        await app._load(str(PETSTORE))
        await pilot.pause()
        tree = app.query_one("#endpoints", Tree)
        app.on_input_changed(Input.Changed(app.query_one("#filter", Input), "user"))
        await pilot.pause()
        # Only the "user" tag group survives.
        assert {str(node.label).split()[0] for node in tree.root.children} == {"user"}


async def test_tui_preloads_initial_spec() -> None:
    app = ClappyApp(initial_spec=str(PETSTORE))
    async with app.run_test() as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.loaded is not None
        assert len(_leaf_labels(app.query_one("#endpoints", Tree))) == 19


async def test_tui_send_builds_signs_and_shows_response(httpx_mock) -> None:
    httpx_mock.add_response(status_code=200, json={"id": 10, "name": "doggie"},
                            headers={"Content-Type": "application/json"})
    app = ClappyApp()
    async with app.run_test() as pilot:
        await app._load(str(PETSTORE))
        await pilot.pause()

        leaf = _find_leaf(app.query_one("#endpoints", Tree), "GET /pet/{petId}")
        await app.on_tree_node_selected(Tree.NodeSelected(leaf))
        await pilot.pause()

        # Fill the request form: absolute server, path param, and an inline api key.
        app._server_input.value = "https://api.test/v3"
        app._param_inputs[("path", "petId")].value = "10"
        app._auth_inputs["api_key"].value = "secret-key"

        await app._send()
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert app.last_response is not None
        assert app.last_response.status_code == 200
        sent = httpx_mock.get_request()
        assert str(sent.url) == "https://api.test/v3/pet/10"
        assert sent.headers["api_key"] == "secret-key"


async def test_tui_send_without_operation_warns() -> None:
    app = ClappyApp()
    async with app.run_test() as pilot:
        await app._load(str(PETSTORE))
        await pilot.pause()
        # No operation selected yet -> _send is a no-op (no crash, no response).
        await app._send()
        await pilot.pause()
        assert app.last_response is None
