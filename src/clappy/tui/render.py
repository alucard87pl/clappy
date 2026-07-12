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

from clappy.core.spec.model import Operation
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
