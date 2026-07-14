"""Normalize a raw OpenAPI 3.x document into the version-agnostic :class:`Api`.

This is the backwards-compatibility seam. :func:`normalize` dispatches on the document's
version; today only :class:`OpenApi3Adapter` is wired. A ``Swagger2Adapter`` will later map
2.0 documents (``host``/``basePath`` → ``servers``, ``definitions`` → schemas,
``securityDefinitions`` → security schemes) into the *same* :class:`Api`, so nothing
downstream changes.

Structural ``$ref``s (a parameter/response/requestBody that is itself a reference into
``components``) are resolved here so the model holds concrete objects. Schema-level ``$ref``s
inside those objects are left intact and resolved lazily later (see
:mod:`clappy.core.spec.refs`).
"""

from __future__ import annotations

import re
from typing import Any

from clappy.core.spec.errors import UnsupportedSpecError
from clappy.core.spec.model import (
    Api,
    ApiKeyLocation,
    MediaType,
    Operation,
    Parameter,
    ParameterLocation,
    RequestBody,
    Response,
    SecurityRequirement,
    SecurityScheme,
    SecuritySchemeType,
    Server,
    ServerVariable,
)
from clappy.core.spec.refs import SchemaResolver

HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


def normalize(raw: dict[str, Any]) -> Api:
    """Map a raw spec document into an :class:`Api`, dispatching on version."""
    swagger = raw.get("swagger")
    if swagger is not None:
        if str(swagger).startswith("2."):
            from clappy.core.spec.swagger2 import Swagger2Adapter

            return Swagger2Adapter(raw).build()
        raise UnsupportedSpecError(f"Unsupported Swagger version {swagger!r}.")

    openapi = raw.get("openapi")
    if openapi is None:
        raise UnsupportedSpecError(
            "Document has no 'openapi' or 'swagger' version field."
        )
    version = str(openapi)
    if not version.startswith("3."):
        raise UnsupportedSpecError(
            f"Unsupported OpenAPI version {version!r}; clappy targets 3.x."
        )
    return OpenApi3Adapter(raw).build()


class OpenApi3Adapter:
    """Maps a validated OpenAPI 3.0/3.1 document into an :class:`Api`."""

    def __init__(self, raw: dict[str, Any]) -> None:
        self._raw = raw
        self._resolver = SchemaResolver(raw)

    def build(self) -> Api:
        info = self._raw.get("info", {})
        servers = self._servers(self._raw.get("servers"))
        schemes = self._security_schemes()
        root_security = self._raw.get("security")  # None means "not specified"
        operations = self._operations(root_security)
        return Api(
            title=info.get("title", "Untitled API"),
            version=str(info.get("version", "")),
            spec_version=str(self._raw.get("openapi", "")),
            description=info.get("description"),
            servers=servers,
            operations=operations,
            security_schemes=schemes,
        )

    # -- dereferencing -----------------------------------------------------

    def _deref(self, node: Any) -> Any:
        """Follow structural ``$ref``s until the node is concrete (guards cycles)."""
        seen: set[str] = set()
        while isinstance(node, dict) and isinstance(node.get("$ref"), str):
            ref = node["$ref"]
            if ref in seen:
                break
            seen.add(ref)
            node = self._resolver.resolve_ref(ref)
        return node

    # -- servers -----------------------------------------------------------

    def _servers(self, raw_servers: Any) -> tuple[Server, ...]:
        if not raw_servers:
            # OpenAPI's documented default when ``servers`` is omitted.
            return (Server(url="/"),)
        return tuple(self._server(s) for s in raw_servers)

    def _server(self, d: dict[str, Any]) -> Server:
        variables = {
            name: ServerVariable(
                default=str(var.get("default", "")),
                enum=tuple(var.get("enum", ())),
                description=var.get("description"),
            )
            for name, var in (d.get("variables") or {}).items()
        }
        return Server(url=d.get("url", ""), description=d.get("description"), variables=variables)

    # -- security ----------------------------------------------------------

    def _security_schemes(self) -> dict[str, SecurityScheme]:
        components = self._raw.get("components") or {}
        raw_schemes = components.get("securitySchemes") or {}
        return {
            name: self._security_scheme(name, self._deref(d))
            for name, d in raw_schemes.items()
        }

    def _security_scheme(self, name: str, d: dict[str, Any]) -> SecurityScheme:
        scheme_type = SecuritySchemeType(d["type"])
        location = None
        if scheme_type is SecuritySchemeType.API_KEY and d.get("in"):
            location = ApiKeyLocation(d["in"])
        return SecurityScheme(
            name=name,
            type=scheme_type,
            description=d.get("description"),
            location=location,
            parameter_name=d.get("name"),
            scheme=d.get("scheme"),
            bearer_format=d.get("bearerFormat"),
            flows=d.get("flows") or {},
            open_id_connect_url=d.get("openIdConnectUrl"),
        )

    def _security_requirements(self, raw_list: Any) -> tuple[SecurityRequirement, ...]:
        if not raw_list:
            return ()
        return tuple(
            SecurityRequirement(
                schemes={name: tuple(scopes or ()) for name, scopes in requirement.items()}
            )
            for requirement in raw_list
        )

    # -- operations --------------------------------------------------------

    def _operations(self, root_security: Any) -> tuple[Operation, ...]:
        paths = self._raw.get("paths") or {}
        operations: list[Operation] = []
        for path, path_item in paths.items():
            path_item = self._deref(path_item)
            if not isinstance(path_item, dict):
                continue
            shared_params = path_item.get("parameters", [])
            for method in HTTP_METHODS:
                op = path_item.get(method)
                if not isinstance(op, dict):
                    continue
                operations.append(
                    self._operation(method, path, op, shared_params, root_security)
                )
        return tuple(operations)

    def _operation(
        self,
        method: str,
        path: str,
        op: dict[str, Any],
        shared_params: list[Any],
        root_security: Any,
    ) -> Operation:
        parameters = self._merge_parameters(shared_params, op.get("parameters", []))

        request_body = None
        if "requestBody" in op:
            request_body = self._request_body(self._deref(op["requestBody"]))

        # Effective auth: operation-level overrides root; ``security: []`` = public.
        # ``.get`` only falls back when the key is absent, preserving an explicit ``[]``.
        raw_security = op.get("security", root_security)
        security = self._security_requirements(raw_security)

        return Operation(
            method=method.upper(),
            path=path,
            operation_id=op.get("operationId") or _synthesize_id(method, path),
            summary=op.get("summary"),
            description=op.get("description"),
            tags=tuple(op.get("tags", ())),
            parameters=parameters,
            request_body=request_body,
            responses=self._responses(op.get("responses", {})),
            security=security,
            servers=self._servers_optional(op.get("servers")),
            deprecated=bool(op.get("deprecated", False)),
        )

    def _servers_optional(self, raw_servers: Any) -> tuple[Server, ...]:
        # Operation-level override only; empty tuple means "inherit the API servers".
        if not raw_servers:
            return ()
        return tuple(self._server(s) for s in raw_servers)

    def _merge_parameters(
        self, shared: list[Any], own: list[Any]
    ) -> tuple[Parameter, ...]:
        merged: dict[tuple[str, str], Parameter] = {}
        for raw_param in [*shared, *own]:
            param = self._parameter(self._deref(raw_param))
            merged[(param.name, param.location.value)] = param
        return tuple(merged.values())

    def _parameter(self, d: dict[str, Any]) -> Parameter:
        schema = d.get("schema")
        if schema is None and isinstance(d.get("content"), dict) and d["content"]:
            first = next(iter(d["content"].values()))
            schema = first.get("schema") if isinstance(first, dict) else None
        return Parameter(
            name=d["name"],
            location=ParameterLocation(d["in"]),
            required=bool(d.get("required", False)),
            schema=schema,
            description=d.get("description"),
            deprecated=bool(d.get("deprecated", False)),
            style=d.get("style"),
            explode=d.get("explode"),
            example=d.get("example"),
        )

    def _request_body(self, d: dict[str, Any]) -> RequestBody:
        return RequestBody(
            content=self._content(d.get("content", {})),
            required=bool(d.get("required", False)),
            description=d.get("description"),
        )

    def _responses(self, raw_responses: dict[str, Any]) -> tuple[Response, ...]:
        responses = []
        for code, node in raw_responses.items():
            node = self._deref(node)
            if not isinstance(node, dict):
                continue
            headers = {
                name: self._deref(header).get("schema", {})
                for name, header in (node.get("headers") or {}).items()
            }
            responses.append(
                Response(
                    status_code=str(code),
                    description=node.get("description"),
                    content=self._content(node.get("content", {})),
                    headers=headers,
                )
            )
        return tuple(responses)

    def _content(self, raw_content: dict[str, Any]) -> tuple[MediaType, ...]:
        return tuple(
            MediaType(
                media_type=media_type,
                schema=(sub or {}).get("schema"),
                example=(sub or {}).get("example"),
                examples=(sub or {}).get("examples", {}),
            )
            for media_type, sub in raw_content.items()
        )


def _synthesize_id(method: str, path: str) -> str:
    """Build a stable operationId for operations that omit one."""
    segments = []
    for segment in path.strip("/").split("/"):
        if not segment:
            continue
        cleaned = re.sub(r"[^0-9A-Za-z]+", "_", segment.replace("{", "").replace("}", ""))
        cleaned = cleaned.strip("_")
        if cleaned:
            segments.append(cleaned)
    slug = "_".join(segments) or "root"
    return f"{method.lower()}_{slug}"
