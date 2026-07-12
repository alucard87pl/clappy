"""Tests for lazy ``$ref`` resolution and the recursive-schema cycle guard."""

from __future__ import annotations

import pytest

from clappy.core.spec import LoadedSpec
from clappy.core.spec.errors import RefResolutionError
from clappy.core.spec.refs import CYCLE_MARKER, TRUNCATED_MARKER, SchemaResolver


def test_resolve_local_pointer() -> None:
    root = {"components": {"schemas": {"Pet": {"type": "object"}}}}
    resolver = SchemaResolver(root)
    assert resolver.resolve_ref("#/components/schemas/Pet") == {"type": "object"}


def test_resolve_root_pointer() -> None:
    root = {"a": 1}
    assert SchemaResolver(root).resolve_ref("#") == root


def test_resolve_pointer_with_escapes() -> None:
    # RFC 6901: ``~1`` decodes to ``/``.
    root = {"paths": {"/pets": {"x": 1}}}
    resolver = SchemaResolver(root)
    assert resolver.resolve_ref("#/paths/~1pets") == {"x": 1}


def test_unresolved_ref_raises() -> None:
    resolver = SchemaResolver({"components": {}})
    with pytest.raises(RefResolutionError):
        resolver.resolve_ref("#/components/schemas/Missing")


def test_external_ref_unsupported() -> None:
    resolver = SchemaResolver({})
    with pytest.raises(RefResolutionError):
        resolver.resolve_ref("other.yaml#/Thing")


def test_expand_inlines_nested_refs() -> None:
    root = {
        "components": {
            "schemas": {
                "Pet": {
                    "type": "object",
                    "properties": {"category": {"$ref": "#/components/schemas/Category"}},
                },
                "Category": {"type": "object", "properties": {"name": {"type": "string"}}},
            }
        }
    }
    resolver = SchemaResolver(root)
    expanded = resolver.expand({"$ref": "#/components/schemas/Pet"})
    assert "$ref" not in expanded
    category = expanded["properties"]["category"]
    assert category["type"] == "object"
    assert category["properties"]["name"] == {"type": "string"}


def test_expand_preserves_sibling_keywords() -> None:
    # OpenAPI 3.1 allows keywords beside ``$ref`` (e.g. a local description).
    root = {"components": {"schemas": {"Base": {"type": "string"}}}}
    resolver = SchemaResolver(root)
    expanded = resolver.expand(
        {"$ref": "#/components/schemas/Base", "description": "an id"}
    )
    assert expanded["type"] == "string"
    assert expanded["description"] == "an id"


def test_recursive_schema_terminates_with_cycle_marker() -> None:
    root = {
        "components": {
            "schemas": {
                "Node": {
                    "type": "object",
                    "properties": {
                        "children": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/Node"},
                        }
                    },
                }
            }
        }
    }
    resolver = SchemaResolver(root)
    expanded = resolver.expand({"$ref": "#/components/schemas/Node"})
    # The self-reference is cut rather than followed forever.
    cyclic = expanded["properties"]["children"]["items"]
    assert cyclic[CYCLE_MARKER] is True
    assert cyclic["$ref"] == "#/components/schemas/Node"


def test_mutually_recursive_schemas_terminate() -> None:
    root = {
        "components": {
            "schemas": {
                "A": {"properties": {"b": {"$ref": "#/components/schemas/B"}}},
                "B": {"properties": {"a": {"$ref": "#/components/schemas/A"}}},
            }
        }
    }
    resolver = SchemaResolver(root)
    expanded = resolver.expand({"$ref": "#/components/schemas/A"})
    # A -> B -> A, where the second A is on the path and gets cut.
    cut = expanded["properties"]["b"]["properties"]["a"]
    assert cut[CYCLE_MARKER] is True


def test_expand_respects_max_depth() -> None:
    root = {
        "components": {
            "schemas": {
                "L0": {"properties": {"next": {"$ref": "#/components/schemas/L1"}}},
                "L1": {"properties": {"next": {"$ref": "#/components/schemas/L2"}}},
                "L2": {"type": "string"},
            }
        }
    }
    resolver = SchemaResolver(root)
    # Follow L0 -> L1 (two ref hops), then refuse to follow L2.
    expanded = resolver.expand({"$ref": "#/components/schemas/L0"}, max_depth=2)
    truncated = expanded["properties"]["next"]["properties"]["next"]
    assert truncated[TRUNCATED_MARKER] is True


def test_expand_real_recursive_fixture(petstore: LoadedSpec) -> None:
    # The whole Pet schema inlines without hanging and leaves no dangling $ref
    # except any intentional cycle markers.
    expanded = petstore.resolver.expand({"$ref": "#/components/schemas/Pet"})
    assert expanded["type"] == "object"
    assert "category" in expanded["properties"]
