"""Tests for assembling a PreparedRequest from an Operation + inputs."""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import pytest

from clappy.core.request import BuildError, RequestInputs, build_request
from clappy.core.spec.model import MediaType, Operation, RequestBody


def op(method: str = "GET", path: str = "/pet", **kw) -> Operation:
    return Operation(method=method, path=path, operation_id="x", **kw)


def test_path_templating() -> None:
    req = build_request(op("GET", "/pet/{petId}"), "https://api.test/v3",
                        RequestInputs(path={"petId": "42"}))
    assert req.url == "https://api.test/v3/pet/42"
    assert req.method == "GET"


def test_missing_path_param_raises() -> None:
    with pytest.raises(BuildError):
        build_request(op("GET", "/pet/{petId}"), "https://api.test", RequestInputs())


def test_base_url_trailing_slash_is_normalized() -> None:
    req = build_request(op("GET", "/pet"), "https://api.test/v3/", RequestInputs())
    assert req.url == "https://api.test/v3/pet"


def test_path_param_is_url_encoded() -> None:
    req = build_request(op("GET", "/items/{id}"), "https://api.test",
                        RequestInputs(path={"id": "a/b c"}))
    assert req.url == "https://api.test/items/a%2Fb%20c"


def test_query_supports_repeatable_values() -> None:
    req = build_request(
        op("GET", "/pet/findByStatus"), "https://api.test",
        RequestInputs(query={"status": ["available", "sold"], "limit": "10"}),
    )
    assert ("status", "available") in req.params
    assert ("status", "sold") in req.params
    assert ("limit", "10") in req.params


def test_json_body_is_serialized() -> None:
    body = RequestBody(content=(MediaType("application/json"),), required=True)
    operation = op("POST", "/pet", request_body=body)
    req = build_request(operation, "https://api.test", RequestInputs(body={"name": "Rex"}))
    assert req.headers["Content-Type"] == "application/json"
    assert json.loads(req.content) == {"name": "Rex"}


def test_form_body_is_urlencoded() -> None:
    req = build_request(
        op("POST", "/login"), "https://api.test",
        RequestInputs(body={"u": "a", "p": "b"}, media_type="application/x-www-form-urlencoded"),
    )
    assert req.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert parse_qs(req.content.decode()) == {"u": ["a"], "p": ["b"]}


def test_raw_string_body_passes_through() -> None:
    req = build_request(op("POST", "/x"), "https://api.test",
                        RequestInputs(body="hello", media_type="text/plain"))
    assert req.content == b"hello"
    assert req.headers["Content-Type"] == "text/plain"


def test_no_body_leaves_content_none() -> None:
    req = build_request(op("GET", "/pet"), "https://api.test", RequestInputs())
    assert req.content is None
