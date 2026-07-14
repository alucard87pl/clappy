"""Map a Swagger 2.0 document into the version-agnostic :class:`Api`.

This proves the backwards-compatibility seam the whole model was built around: a 2.0 spec is
normalized into the *same* :class:`~clappy.core.spec.model.Api` as OpenAPI 3.x, so the
request builder, auth, TUI, and CLI work on it unchanged.

The main shape differences handled here:
- ``host`` + ``basePath`` + ``schemes`` → :class:`Server` list
- non-body parameters carry their JSON-Schema keywords inline (``type``/``items``/…) rather
  than under ``schema``; ``in: body`` and ``in: formData`` parameters become a request body
- ``produces`` supplies response media types; ``consumes`` supplies request media types
- ``securityDefinitions`` (basic / apiKey / oauth2) → :class:`SecurityScheme`
- schema ``$ref``s point at ``#/definitions/...`` (resolved lazily, as for 3.x)
"""

from __future__ import annotations

from typing import Any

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
)
from clappy.core.spec.normalize import HTTP_METHODS, _synthesize_id
from clappy.core.spec.refs import SchemaResolver

# Keys on a non-body parameter that are metadata, not part of its JSON Schema.
_PARAM_META = {"name", "in", "description", "required", "collectionFormat", "allowEmptyValue"}


class Swagger2Adapter:
    """Maps a Swagger 2.0 document into an :class:`Api`."""

    def __init__(self, raw: dict[str, Any]) -> None:
        self._raw = raw
        self._resolver = SchemaResolver(raw)

    def build(self) -> Api:
        info = self._raw.get("info", {})
        root_security = self._raw.get("security")
        return Api(
            title=info.get("title", "Untitled API"),
            version=str(info.get("version", "")),
            spec_version=str(self._raw.get("swagger", "2.0")),
            description=info.get("description"),
            servers=self._servers(),
            operations=self._operations(root_security),
            security_schemes=self._security_schemes(),
        )

    # -- dereferencing -----------------------------------------------------

    def _deref(self, node: Any) -> Any:
        seen: set[str] = set()
        while isinstance(node, dict) and isinstance(node.get("$ref"), str):
            ref = node["$ref"]
            if ref in seen:
                break
            seen.add(ref)
            node = self._resolver.resolve_ref(ref)
        return node

    # -- servers -----------------------------------------------------------

    def _servers(self) -> tuple[Server, ...]:
        host = self._raw.get("host")
        base_path = self._raw.get("basePath", "")
        if not host:
            return (Server(url=base_path or "/"),)
        schemes = self._raw.get("schemes") or ["https"]
        return tuple(Server(url=f"{scheme}://{host}{base_path}") for scheme in schemes)

    # -- security ----------------------------------------------------------

    def _security_schemes(self) -> dict[str, SecurityScheme]:
        return {
            name: self._security_scheme(name, self._deref(d))
            for name, d in (self._raw.get("securityDefinitions") or {}).items()
        }

    def _security_scheme(self, name: str, d: dict[str, Any]) -> SecurityScheme:
        kind = d.get("type")
        if kind == "basic":
            return SecurityScheme(name=name, type=SecuritySchemeType.HTTP, scheme="basic",
                                  description=d.get("description"))
        if kind == "apiKey":
            location = ApiKeyLocation(d["in"]) if d.get("in") else None
            return SecurityScheme(name=name, type=SecuritySchemeType.API_KEY, location=location,
                                  parameter_name=d.get("name"), description=d.get("description"))
        if kind == "oauth2":
            flows = {
                "flow": d.get("flow"),
                "authorizationUrl": d.get("authorizationUrl"),
                "tokenUrl": d.get("tokenUrl"),
                "scopes": d.get("scopes", {}),
            }
            return SecurityScheme(name=name, type=SecuritySchemeType.OAUTH2, flows=flows,
                                  description=d.get("description"))
        # Unknown type: keep it addressable without crashing.
        return SecurityScheme(name=name, type=SecuritySchemeType.API_KEY,
                              description=d.get("description"))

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
            shared = path_item.get("parameters", [])
            for method in HTTP_METHODS:
                op = path_item.get(method)
                if isinstance(op, dict):
                    operations.append(self._operation(method, path, op, shared, root_security))
        return tuple(operations)

    def _operation(
        self, method: str, path: str, op: dict[str, Any], shared: list[Any], root_security: Any
    ) -> Operation:
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for raw_param in [*shared, *op.get("parameters", [])]:
            param = self._deref(raw_param)
            merged[(param["name"], param["in"])] = param

        parameters: list[Parameter] = []
        body_param: dict[str, Any] | None = None
        form_params: list[dict[str, Any]] = []
        for param in merged.values():
            location = param.get("in")
            if location == "body":
                body_param = param
            elif location == "formData":
                form_params.append(param)
            else:
                parameters.append(self._parameter(param))

        consumes = op.get("consumes") or self._raw.get("consumes")
        request_body = None
        if body_param is not None:
            request_body = self._body_request_body(body_param, consumes)
        elif form_params:
            request_body = self._form_request_body(form_params, consumes)

        raw_security = op.get("security", root_security)

        return Operation(
            method=method.upper(),
            path=path,
            operation_id=op.get("operationId") or _synthesize_id(method, path),
            summary=op.get("summary"),
            description=op.get("description"),
            tags=tuple(op.get("tags", ())),
            parameters=tuple(parameters),
            request_body=request_body,
            responses=self._responses(op),
            security=self._security_requirements(raw_security),
            deprecated=bool(op.get("deprecated", False)),
        )

    def _parameter(self, param: dict[str, Any]) -> Parameter:
        schema = {k: v for k, v in param.items() if k not in _PARAM_META}
        return Parameter(
            name=param["name"],
            location=ParameterLocation(param["in"]),
            required=bool(param.get("required", False)),
            schema=schema or None,
            description=param.get("description"),
        )

    def _body_request_body(
        self, body_param: dict[str, Any], consumes: list[str] | None
    ) -> RequestBody:
        media_types = consumes or ["application/json"]
        schema = body_param.get("schema")
        content = tuple(MediaType(media_type=mt, schema=schema) for mt in media_types)
        return RequestBody(content=content, required=bool(body_param.get("required", False)),
                           description=body_param.get("description"))

    def _form_request_body(
        self, form_params: list[dict[str, Any]], consumes: list[str] | None
    ) -> RequestBody:
        media_types = consumes or ["application/x-www-form-urlencoded"]
        properties = {p["name"]: {k: v for k, v in p.items() if k not in _PARAM_META}
                      for p in form_params}
        required = [p["name"] for p in form_params if p.get("required")]
        schema: dict[str, Any] = {"type": "object", "properties": properties}
        if required:
            schema["required"] = required
        content = tuple(MediaType(media_type=mt, schema=schema) for mt in media_types)
        return RequestBody(content=content, required=bool(required))

    def _responses(self, op: dict[str, Any]) -> tuple[Response, ...]:
        produces = op.get("produces") or self._raw.get("produces") or ["application/json"]
        responses: list[Response] = []
        for code, node in (op.get("responses") or {}).items():
            node = self._deref(node)
            if not isinstance(node, dict):
                continue
            schema = node.get("schema")
            content = (
                tuple(MediaType(media_type=mt, schema=schema) for mt in produces)
                if schema is not None else ()
            )
            headers = {
                name: {k: v for k, v in header.items() if k != "description"}
                for name, header in (node.get("headers") or {}).items()
            }
            responses.append(Response(status_code=str(code), description=node.get("description"),
                                      content=content, headers=headers))
        return tuple(responses)
