"""Turn an :class:`~clappy.core.spec.model.Operation` plus user-supplied inputs into a
:class:`~clappy.core.http.PreparedRequest`.

The builder is pure and transport-agnostic: it templates the path, assembles the query and
headers, and encodes the body. It does *not* apply auth (that is
:mod:`clappy.core.auth.apply`) or send anything.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode

from clappy.core.http import PreparedRequest
from clappy.core.spec.model import Operation

_UNSET = object()

# Media types we know how to encode a structured (non-string) body into.
_JSON_TYPES = ("application/json",)
_FORM_TYPE = "application/x-www-form-urlencoded"


class BuildError(Exception):
    """The request could not be assembled (e.g. a required path parameter is missing)."""


@dataclass(slots=True)
class RequestInputs:
    """User-provided values for one call."""

    path: dict[str, str] = field(default_factory=dict)
    query: dict[str, str | list[str]] = field(default_factory=dict)
    header: dict[str, str] = field(default_factory=dict)
    cookie: dict[str, str] = field(default_factory=dict)
    body: Any = _UNSET
    media_type: str | None = None

    @property
    def has_body(self) -> bool:
        return self.body is not _UNSET


def build_request(
    operation: Operation, base_url: str, inputs: RequestInputs | None = None
) -> PreparedRequest:
    """Assemble a :class:`PreparedRequest` for ``operation`` against ``base_url``."""
    inputs = inputs or RequestInputs()
    url = _resolve_url(operation, base_url, inputs.path)

    request = PreparedRequest(method=operation.method, url=url)
    request.params = _query_params(inputs.query)
    request.headers = dict(inputs.header)
    request.cookies = dict(inputs.cookie)

    if inputs.has_body:
        _encode_body(operation, inputs, request)

    return request


def _resolve_url(operation: Operation, base_url: str, path_values: dict[str, str]) -> str:
    path = operation.path
    for name in _path_placeholders(path):
        if name not in path_values:
            raise BuildError(f"Missing required path parameter: {name!r}")
        path = path.replace("{" + name + "}", quote(str(path_values[name]), safe=""))
    return base_url.rstrip("/") + "/" + path.lstrip("/")


def _path_placeholders(path: str) -> list[str]:
    names: list[str] = []
    depth = 0
    current = ""
    for char in path:
        if char == "{":
            depth, current = 1, ""
        elif char == "}" and depth:
            depth = 0
            names.append(current)
        elif depth:
            current += char
    return names


def _query_params(query: dict[str, str | list[str]]) -> list[tuple[str, str]]:
    params: list[tuple[str, str]] = []
    for name, value in query.items():
        if isinstance(value, (list, tuple)):
            params.extend((name, str(item)) for item in value)
        else:
            params.append((name, str(value)))
    return params


def _encode_body(operation: Operation, inputs: RequestInputs, request: PreparedRequest) -> None:
    media_type = inputs.media_type or _default_media_type(operation)
    body = inputs.body

    if isinstance(body, bytes):
        request.content = body
    elif media_type in _JSON_TYPES or media_type.endswith("+json"):
        request.content = json.dumps(body).encode("utf-8")
    elif media_type == _FORM_TYPE:
        request.content = urlencode(_form_pairs(body)).encode("utf-8")
    elif isinstance(body, str):
        request.content = body.encode("utf-8")
    else:
        # Unknown structured type: fall back to JSON bytes so nothing is silently dropped.
        request.content = json.dumps(body).encode("utf-8")

    request.headers.setdefault("Content-Type", media_type)


def _default_media_type(operation: Operation) -> str:
    if operation.request_body is not None:
        selected = operation.request_body.select()
        if selected is not None:
            return selected.media_type
    return "application/json"


def _form_pairs(body: Any) -> list[tuple[str, str]]:
    if isinstance(body, dict):
        pairs: list[tuple[str, str]] = []
        for key, value in body.items():
            if isinstance(value, (list, tuple)):
                pairs.extend((key, str(item)) for item in value)
            else:
                pairs.append((key, str(value)))
        return pairs
    raise BuildError("Form-encoded body must be a mapping of fields to values.")
