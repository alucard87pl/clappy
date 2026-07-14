"""Render an :class:`~clappy.core.spec.model.Operation` as a Rich renderable.

Kept separate from the app so it stays a pure ``Operation -> renderable`` function that is
easy to unit-test. Request/response schemas are expanded through the
:class:`~clappy.core.spec.refs.SchemaResolver` (with its cycle guard) so ``$ref``s show
their real shape without hanging on recursive definitions.
"""

from __future__ import annotations

import json
from typing import Any

from rich.console import Group, RenderableType
from rich.rule import Rule
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from clappy.core.http import HttpResponse
from clappy.core.spec.model import Operation, SecurityScheme, SecuritySchemeType
from clappy.core.spec.refs import SchemaResolver

# Cap on the expanded-schema JSON preview so a huge model does not flood the pane.
_MAX_SCHEMA_CHARS = 6000

_METHOD_STYLES = {
    "GET": "bold green",
    "POST": "bold yellow",
    "PUT": "bold blue",
    "PATCH": "bold blue",
    "DELETE": "bold red",
}


def schema_type(schema: dict[str, Any] | None) -> str:
    """A short human label for a JSON Schema fragment (best-effort)."""
    if not schema:
        return ""
    ref = schema.get("$ref")
    if isinstance(ref, str):
        return ref.rsplit("/", 1)[-1]
    kind = schema.get("type")
    if kind == "array":
        return f"array[{schema_type(schema.get('items')) or 'any'}]"
    if kind:
        return str(kind)
    if "enum" in schema:
        return "enum"
    if any(key in schema for key in ("allOf", "oneOf", "anyOf")):
        return "composed"
    return "object" if "properties" in schema else "any"


def auth_hint(scheme: SecurityScheme | None) -> str:
    """A short hint for what to type as a credential for ``scheme``."""
    if scheme is None:
        return "value"
    if scheme.type is SecuritySchemeType.API_KEY:
        location = scheme.location.value if scheme.location else "header"
        return f"apiKey in {location}"
    if scheme.type is SecuritySchemeType.HTTP:
        return "user:pass" if (scheme.scheme or "").lower() == "basic" else "bearer token"
    if scheme.type in (SecuritySchemeType.OAUTH2, SecuritySchemeType.OPEN_ID_CONNECT):
        return "access token"
    return "value"


def render_operation(op: Operation, resolver: SchemaResolver | None = None) -> RenderableType:
    """Build the detail view for a single operation."""
    parts: list[RenderableType] = [_heading(op)]

    if op.summary:
        parts.append(Text(op.summary, style="italic"))
    if op.description:
        parts.append(Text(op.description.strip()))
    parts.append(Text(f"operationId: {op.operation_id}", style="dim"))

    if op.parameters:
        parts.append(Rule("Parameters", style="dim"))
        parts.append(_parameters_table(op))

    if op.request_body is not None:
        parts.append(Rule("Request body", style="dim"))
        parts.extend(_request_body(op, resolver))

    if op.responses:
        parts.append(Rule("Responses", style="dim"))
        parts.append(_responses_table(op))

    parts.append(Rule("Security", style="dim"))
    parts.append(_security(op))

    return Group(*parts)


def _heading(op: Operation) -> Text:
    heading = Text()
    heading.append(f"{op.method} ", style=_METHOD_STYLES.get(op.method, "bold"))
    heading.append(op.path, style="bold")
    if op.deprecated:
        heading.append("  (deprecated)", style="strike red")
    return heading


def _parameters_table(op: Operation) -> Table:
    table = Table(expand=True, show_edge=False, pad_edge=False)
    table.add_column("Name", style="cyan", no_wrap=True)
    table.add_column("In")
    table.add_column("Req", justify="center")
    table.add_column("Type")
    table.add_column("Description", overflow="fold")
    for param in op.parameters:
        table.add_row(
            param.name,
            param.location.value,
            "●" if param.required else "",
            schema_type(param.schema),
            (param.description or "").strip(),
        )
    return table


def _request_body(op: Operation, resolver: SchemaResolver | None) -> list[RenderableType]:
    body = op.request_body
    assert body is not None
    media = body.select() or (body.content[0] if body.content else None)
    label = Text()
    if media is not None:
        label.append(media.media_type, style="magenta")
    label.append("  required" if body.required else "  optional", style="dim")
    out: list[RenderableType] = [label]
    if media is not None and media.schema is not None:
        out.append(_schema_preview(media.schema, resolver))
    return out


def _responses_table(op: Operation) -> Table:
    table = Table(expand=True, show_edge=False, pad_edge=False)
    table.add_column("Status", style="green", no_wrap=True)
    table.add_column("Content-Type")
    table.add_column("Description", overflow="fold")
    for response in op.responses:
        content_types = ", ".join(mt.media_type for mt in response.content)
        table.add_row(response.status_code, content_types, (response.description or "").strip())
    return table


def _security(op: Operation) -> RenderableType:
    if not op.security:
        return Text("None (public)", style="dim")
    alternatives = []
    for requirement in op.security:
        if requirement.is_public:
            alternatives.append("(optional / anonymous)")
            continue
        parts = []
        for name, scopes in requirement.schemes.items():
            parts.append(f"{name} [{', '.join(scopes)}]" if scopes else name)
        alternatives.append(" AND ".join(parts))
    return Text("  OR  ".join(alternatives))


def _schema_preview(schema: dict[str, Any], resolver: SchemaResolver | None) -> Syntax:
    expanded = resolver.expand(schema) if resolver is not None else schema
    text = json.dumps(expanded, indent=2, ensure_ascii=False)
    if len(text) > _MAX_SCHEMA_CHARS:
        text = text[:_MAX_SCHEMA_CHARS] + "\n… (truncated)"
    return Syntax(text, "json", theme="ansi_dark", background_color="default")


# -- response + request-body helpers (used by the TUI Send flow) -----------

_MAX_BODY_CHARS = 40000


def render_response(response: HttpResponse) -> RenderableType:
    """Render an :class:`HttpResponse` as a status line, header table, and body."""
    color = "green" if response.ok else "red"
    status = Text(f"HTTP {response.status_code} {response.reason_phrase}", style=f"bold {color}")
    status.append(f"   {response.elapsed_seconds * 1000:.0f} ms", style="dim")
    parts: list[RenderableType] = [status, Rule("Headers", style="dim")]

    header_table = Table(expand=True, show_edge=False, pad_edge=False, show_header=False)
    header_table.add_column("Name", style="cyan", no_wrap=True)
    header_table.add_column("Value", overflow="fold")
    for name, value in response.headers:
        header_table.add_row(name, value)
    parts.append(header_table)

    parts.append(Rule("Body", style="dim"))
    parts.append(_response_body(response))
    return Group(*parts)


def _response_body(response: HttpResponse) -> RenderableType:
    text = response.text
    if not text:
        return Text("(empty)", style="dim")
    truncated = len(text) > _MAX_BODY_CHARS
    content_type = response.content_type or ""
    if "json" in content_type:
        try:
            pretty = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        except ValueError:
            pretty = text
        if len(pretty) > _MAX_BODY_CHARS:
            pretty = pretty[:_MAX_BODY_CHARS] + "\n… (truncated)"
        return Syntax(pretty, "json", theme="ansi_dark", background_color="default")
    body = text[:_MAX_BODY_CHARS] + ("\n… (truncated)" if truncated else "")
    return Text(body)


def body_skeleton(schema: dict[str, Any] | None, resolver: SchemaResolver | None) -> str:
    """A minimal JSON example generated from a request-body schema (empty string if none)."""
    if not schema:
        return ""
    expanded = resolver.expand(schema, max_depth=8) if resolver is not None else schema
    return json.dumps(_example(expanded, 0), indent=2, ensure_ascii=False)


def _example(schema: Any, depth: int) -> Any:
    if not isinstance(schema, dict):
        return None
    for key in ("example", "default"):
        if key in schema:
            return schema[key]
    if schema.get("enum"):
        return schema["enum"][0]

    kind = schema.get("type")
    if isinstance(kind, list):
        kind = kind[0] if kind else None
    if kind == "object" or "properties" in schema:
        if depth > 6:
            return {}
        properties: dict[str, Any] = schema.get("properties", {})
        required = set(schema.get("required", ()))
        chosen = {k: v for k, v in properties.items() if not required or k in required}
        return {name: _example(sub, depth + 1) for name, sub in chosen.items()}
    if kind == "array":
        item = _example(schema.get("items", {}), depth + 1)
        return [item] if item is not None else []
    if kind in ("integer", "number"):
        return 0
    if kind == "boolean":
        return False
    return ""
