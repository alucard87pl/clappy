"""The version-agnostic domain model (``ApiModel``).

This is clappy's own normalized representation of an API — deliberately **not** a
passthrough of the raw spec. An ``OpenApi3Adapter`` (see :mod:`clappy.core.spec.normalize`)
maps a 3.x document into it; a future ``Swagger2Adapter`` will map a 2.0 document into the
*same* shape. Everything downstream (request builder, auth, TUI, CLI) works off these
types and never branches on spec version.

JSON Schemas (parameter/body/response schemas) are kept as raw ``dict`` fragments that may
still contain ``$ref``. They are resolved lazily via
:class:`clappy.core.spec.refs.SchemaResolver` when a form is rendered — see that module for
why we do not eagerly inline (recursive schemas).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

# A raw JSON Schema fragment. May contain a top-level or nested ``$ref``.
JsonSchema = dict[str, Any]


class ParameterLocation(StrEnum):
    PATH = "path"
    QUERY = "query"
    HEADER = "header"
    COOKIE = "cookie"


class SecuritySchemeType(StrEnum):
    API_KEY = "apiKey"
    HTTP = "http"
    OAUTH2 = "oauth2"
    OPEN_ID_CONNECT = "openIdConnect"
    MUTUAL_TLS = "mutualTLS"


class ApiKeyLocation(StrEnum):
    HEADER = "header"
    QUERY = "query"
    COOKIE = "cookie"


@dataclass(frozen=True, slots=True)
class ServerVariable:
    default: str
    enum: tuple[str, ...] = ()
    description: str | None = None


@dataclass(frozen=True, slots=True)
class Server:
    url: str
    description: str | None = None
    variables: dict[str, ServerVariable] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Parameter:
    name: str
    location: ParameterLocation
    required: bool = False
    schema: JsonSchema | None = None
    description: str | None = None
    deprecated: bool = False
    style: str | None = None
    explode: bool | None = None
    example: Any = None


@dataclass(frozen=True, slots=True)
class MediaType:
    media_type: str
    schema: JsonSchema | None = None
    example: Any = None
    examples: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RequestBody:
    content: tuple[MediaType, ...] = ()
    required: bool = False
    description: str | None = None

    def select(self, preferred: tuple[str, ...] = ("application/json",)) -> MediaType | None:
        """Pick the best media type: a preferred one, else the first available."""
        return _select_media_type(self.content, preferred)


@dataclass(frozen=True, slots=True)
class Response:
    status_code: str  # "200", "404", "default"
    description: str | None = None
    content: tuple[MediaType, ...] = ()
    headers: dict[str, JsonSchema] = field(default_factory=dict)

    def select(self, preferred: tuple[str, ...] = ("application/json",)) -> MediaType | None:
        return _select_media_type(self.content, preferred)


@dataclass(frozen=True, slots=True)
class SecurityScheme:
    """A security scheme from ``components.securitySchemes``, keyed by ``name``."""

    name: str
    type: SecuritySchemeType
    description: str | None = None
    # apiKey
    location: ApiKeyLocation | None = None
    parameter_name: str | None = None
    # http
    scheme: str | None = None  # "bearer" | "basic" | ...
    bearer_format: str | None = None
    # oauth2 / openIdConnect (parsed but flows not driven interactively in v1)
    flows: dict[str, Any] = field(default_factory=dict)
    open_id_connect_url: str | None = None


@dataclass(frozen=True, slots=True)
class SecurityRequirement:
    """One alternative in an operation's ``security`` list.

    ``schemes`` maps a scheme name to its required scopes; every key must be
    satisfied (logical AND). An empty mapping means the operation is public.
    """

    schemes: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def is_public(self) -> bool:
        return not self.schemes


@dataclass(frozen=True, slots=True)
class Operation:
    method: str  # upper-case HTTP verb, e.g. "GET"
    path: str  # templated path, e.g. "/pet/{petId}"
    operation_id: str  # spec operationId, or a synthesized stable id
    summary: str | None = None
    description: str | None = None
    tags: tuple[str, ...] = ()
    parameters: tuple[Parameter, ...] = ()
    request_body: RequestBody | None = None
    responses: tuple[Response, ...] = ()
    # Effective (already resolved) auth alternatives; the list is a logical OR.
    # An empty tuple means the operation is public.
    security: tuple[SecurityRequirement, ...] = ()
    servers: tuple[Server, ...] = ()  # operation-level server override, if any
    deprecated: bool = False

    @property
    def label(self) -> str:
        return f"{self.method} {self.path}"


@dataclass(frozen=True, slots=True)
class Api:
    """The whole normalized API — the root of the domain model."""

    title: str
    version: str
    spec_version: str  # source spec version, e.g. "3.0.3"
    description: str | None = None
    servers: tuple[Server, ...] = ()
    operations: tuple[Operation, ...] = ()
    security_schemes: dict[str, SecurityScheme] = field(default_factory=dict)

    def operation(self, operation_id: str) -> Operation | None:
        for op in self.operations:
            if op.operation_id == operation_id:
                return op
        return None

    def by_tag(self) -> dict[str, list[Operation]]:
        """Group operations by tag (untagged ops go under ``"default"``)."""
        grouped: dict[str, list[Operation]] = {}
        for op in self.operations:
            for tag in op.tags or ("default",):
                grouped.setdefault(tag, []).append(op)
        return grouped


def _select_media_type(
    content: tuple[MediaType, ...], preferred: tuple[str, ...]
) -> MediaType | None:
    if not content:
        return None
    by_type = {mt.media_type: mt for mt in content}
    for candidate in preferred:
        if candidate in by_type:
            return by_type[candidate]
    return content[0]
