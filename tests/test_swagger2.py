"""Tests for the Swagger 2.0 adapter — the backwards-compat seam.

A 2.0 spec must normalize into the *same* ``Api`` shape as 3.x, so the same builder/auth
work on it. These tests assert the mapping and then exercise build_request on a 2.0
operation end to end.
"""

from __future__ import annotations

from clappy.core.request import RequestInputs, build_request
from clappy.core.spec import LoadedSpec, normalize
from clappy.core.spec.model import (
    ApiKeyLocation,
    ParameterLocation,
    SecuritySchemeType,
)
from tests.conftest import minimal_swagger2


def test_spec_version_and_operation_count(petstore_v2: LoadedSpec) -> None:
    api = petstore_v2.api
    assert api.spec_version == "2.0"
    assert len(api.operations) == 20


def test_servers_from_host_basepath_schemes(petstore_v2: LoadedSpec) -> None:
    urls = [s.url for s in petstore_v2.api.servers]
    assert urls == ["https://petstore.swagger.io/v2", "http://petstore.swagger.io/v2"]


def test_relative_server_when_no_host() -> None:
    api = normalize(minimal_swagger2(basePath="/api"))
    assert [s.url for s in api.servers] == ["/api"]


def test_security_schemes_mapped(petstore_v2: LoadedSpec) -> None:
    schemes = petstore_v2.api.security_schemes
    assert schemes["api_key"].type is SecuritySchemeType.API_KEY
    assert schemes["api_key"].location is ApiKeyLocation.HEADER
    assert schemes["api_key"].parameter_name == "api_key"
    assert schemes["petstore_auth"].type is SecuritySchemeType.OAUTH2
    assert schemes["petstore_auth"].flows["scopes"]


def test_non_body_array_parameter(petstore_v2: LoadedSpec) -> None:
    op = petstore_v2.api.operation("findPetsByStatus")
    assert op is not None
    (status,) = op.parameters
    assert status.location is ParameterLocation.QUERY
    assert status.required is True
    assert status.schema["type"] == "array"


def test_path_parameter_schema(petstore_v2: LoadedSpec) -> None:
    op = petstore_v2.api.operation("getPetById")
    assert op is not None
    (pet_id,) = op.parameters
    assert pet_id.location is ParameterLocation.PATH
    assert pet_id.schema["type"] == "integer"


def test_body_parameter_becomes_request_body(petstore_v2: LoadedSpec) -> None:
    op = petstore_v2.api.operation("addPet")
    assert op is not None and op.request_body is not None
    assert op.request_body.required is True
    assert [mt.media_type for mt in op.request_body.content] == [
        "application/json", "application/xml",
    ]
    assert op.request_body.content[0].schema == {"$ref": "#/definitions/Pet"}


def test_formdata_becomes_object_request_body(petstore_v2: LoadedSpec) -> None:
    op = petstore_v2.api.operation("updatePetWithForm")
    assert op is not None and op.request_body is not None
    media = op.request_body.select(("application/x-www-form-urlencoded",))
    assert media is not None and media.media_type == "application/x-www-form-urlencoded"
    assert set(media.schema["properties"]) == {"name", "status"}


def test_definitions_ref_resolves(petstore_v2: LoadedSpec) -> None:
    expanded = petstore_v2.resolver.expand({"$ref": "#/definitions/Pet"})
    assert expanded["type"] == "object"
    assert "name" in expanded["properties"]


def test_build_request_works_on_swagger2_operation(petstore_v2: LoadedSpec) -> None:
    # The whole point of the seam: the 3.x request builder works on a 2.0 operation.
    op = petstore_v2.api.operation("getPetById")
    base = petstore_v2.api.servers[0].url
    request = build_request(op, base, RequestInputs(path={"petId": "10"}))
    assert request.method == "GET"
    assert request.url == "https://petstore.swagger.io/v2/pet/10"


def test_response_content_from_produces(petstore_v2: LoadedSpec) -> None:
    op = petstore_v2.api.operation("findPetsByStatus")
    assert op is not None
    ok = next(r for r in op.responses if r.status_code == "200")
    assert any(mt.media_type == "application/json" for mt in ok.content)
