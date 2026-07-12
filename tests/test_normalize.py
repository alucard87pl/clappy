"""Tests for normalizing OpenAPI 3.x into the version-agnostic model."""

from __future__ import annotations

import pytest

from clappy.core.spec import LoadedSpec, load_spec, normalize
from clappy.core.spec.errors import UnsupportedSpecError
from clappy.core.spec.model import (
    ApiKeyLocation,
    ParameterLocation,
    SecuritySchemeType,
    Server,
)
from tests.conftest import minimal_spec


def test_operation_count_and_lookup(petstore: LoadedSpec) -> None:
    api = petstore.api
    assert len(api.operations) == 19
    op = api.operation("findPetsByStatus")
    assert op is not None
    assert op.method == "GET"
    assert op.path == "/pet/findByStatus"
    assert op.tags == ("pet",)


def test_unknown_operation_returns_none(petstore: LoadedSpec) -> None:
    assert petstore.api.operation("nope") is None


def test_parameters_are_typed(petstore: LoadedSpec) -> None:
    op = petstore.api.operation("findPetsByStatus")
    assert op is not None
    (status,) = op.parameters
    assert status.name == "status"
    assert status.location is ParameterLocation.QUERY
    assert status.required is True
    assert status.schema is not None and status.schema["enum"]


def test_request_body_media_type_selection(petstore: LoadedSpec) -> None:
    op = petstore.api.operation("addPet")
    assert op is not None
    assert op.request_body is not None
    assert op.request_body.required is True
    selected = op.request_body.select()
    assert selected is not None
    assert selected.media_type == "application/json"


def test_security_schemes_parsed(petstore: LoadedSpec) -> None:
    schemes = petstore.api.security_schemes
    assert set(schemes) == {"petstore_auth", "api_key"}

    api_key = schemes["api_key"]
    assert api_key.type is SecuritySchemeType.API_KEY
    assert api_key.location is ApiKeyLocation.HEADER
    assert api_key.parameter_name == "api_key"

    oauth = schemes["petstore_auth"]
    assert oauth.type is SecuritySchemeType.OAUTH2
    assert oauth.flows  # flows preserved for later


def test_operation_security_resolved(petstore: LoadedSpec) -> None:
    op = petstore.api.operation("findPetsByStatus")
    assert op is not None
    (requirement,) = op.security
    assert dict(requirement.schemes) == {
        "petstore_auth": ("write:pets", "read:pets")
    }


def test_grouping_by_tag(petstore: LoadedSpec) -> None:
    grouped = petstore.api.by_tag()
    assert set(grouped) == {"pet", "store", "user"}
    assert all(grouped.values())


def test_default_server_when_omitted() -> None:
    api = normalize(minimal_spec())
    assert api.servers == (Server(url="/"),)


def test_servers_normalized() -> None:
    api = normalize(
        minimal_spec(servers=[{"url": "https://api.example.com/v1", "description": "prod"}])
    )
    assert api.servers[0].url == "https://api.example.com/v1"
    assert api.servers[0].description == "prod"


def test_synthesized_operation_id() -> None:
    api = normalize(
        minimal_spec(
            paths={"/widgets/{id}": {"get": {"responses": {"200": {"description": "ok"}}}}}
        )
    )
    (op,) = api.operations
    assert op.operation_id == "get_widgets_id"


def test_operation_overrides_root_security_to_public() -> None:
    api = normalize(
        minimal_spec(
            security=[{"api_key": []}],
            paths={
                "/private": {"get": {"responses": {"200": {"description": "ok"}}}},
                "/public": {
                    "get": {"security": [], "responses": {"200": {"description": "ok"}}}
                },
            },
        )
    )
    private = api.operation("get_private")
    public = api.operation("get_public")
    assert private is not None and public is not None
    # Inherits the root requirement...
    assert dict(private.security[0].schemes) == {"api_key": ()}
    # ...while the explicit empty list makes the operation public.
    assert public.security == ()


def test_path_level_parameters_merged() -> None:
    api = normalize(
        minimal_spec(
            paths={
                "/things/{id}": {
                    "parameters": [
                        {"name": "id", "in": "path", "required": True,
                         "schema": {"type": "string"}}
                    ],
                    "get": {
                        "parameters": [
                            {"name": "verbose", "in": "query",
                             "schema": {"type": "boolean"}}
                        ],
                        "responses": {"200": {"description": "ok"}},
                    },
                }
            }
        )
    )
    (op,) = api.operations
    names = {p.name for p in op.parameters}
    assert names == {"id", "verbose"}


def test_reject_non_3x_version() -> None:
    with pytest.raises(UnsupportedSpecError):
        load_spec({"openapi": "4.0.0", "info": {"title": "future", "version": "1"},
                   "paths": {}}, validate=False)
