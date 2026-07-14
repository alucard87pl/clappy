"""Typer CLI — a thin, scriptable layer over ``clappy.core``.

Commands:
  load    fetch/validate/cache a spec and make it active
  ls      list operations of the active (or --spec) spec
  show    print an operation's detail
  call    build, sign, and send a request; print the response
  export  render a request as a curl / httpx snippet (no send)
  auth    manage stored credentials (secrets go to the OS keychain)
  version print the clappy version
"""

from __future__ import annotations

import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.json import JSON
from rich.table import Table

from clappy import __version__
from clappy.core.auth import (
    ApiKeyCredential,
    AuthError,
    BasicCredential,
    BearerCredential,
    Credential,
    apply,
    delete_credential,
    load_credential,
    save_credential,
)
from clappy.core.history import HistoryStore, entry_from, sensitive_keys
from clappy.core.http import HttpError, PreparedRequest, send
from clappy.core.request import RequestInputs, build_request, to_curl, to_httpx
from clappy.core.spec import LoadedSpec, load_spec
from clappy.core.spec.errors import SpecError
from clappy.core.spec.model import Operation, ParameterLocation, SecuritySchemeType
from clappy.core.workspace import Workspace, WorkspaceError, absolute_base_url

app = typer.Typer(
    name="clappy",
    help="A terminal client for any OpenAPI 3.x (Swagger-compatible) API.",
    no_args_is_help=True,
    add_completion=True,
)
auth_app = typer.Typer(help="Manage stored credentials (secrets live in the OS keychain).")
app.add_typer(auth_app, name="auth")

console = Console()
err_console = Console(stderr=True)

_BODY_PREVIEW_LIMIT = 20000


@app.callback()
def _root() -> None:
    """Keep clappy a multi-command app so subcommands are always required."""


@app.command()
def version() -> None:
    """Print the clappy version."""
    typer.echo(f"clappy {__version__}")


def command_names() -> set[str]:
    """Names of the registered CLI subcommands (used by the entry-point router)."""
    from typer.main import get_command

    click_command = get_command(app)
    return set(getattr(click_command, "commands", {}).keys())


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------


@app.command()
def load(
    source: str = typer.Argument(..., help="Spec URL or file path (JSON or YAML)."),
    name: str | None = typer.Option(None, "--name", "-n", help="Name to cache it under."),
) -> None:
    """Fetch, validate, and cache a spec, making it the active one."""
    ws = _workspace()
    try:
        loaded = load_spec(source)
    except SpecError as exc:
        _fail(str(exc))
    stored = ws.save(loaded, name=name)
    api = loaded.api
    console.print(
        f"Loaded [bold]{api.title}[/] ({api.spec_version}) as [cyan]{stored}[/] — "
        f"{len(api.operations)} operations."
    )


@app.command("ls")
def list_operations(
    tag: str | None = typer.Option(None, "--tag", "-t", help="Only this tag."),
    grep: str | None = typer.Option(None, "--grep", "-g", help="Substring filter."),
    spec: str | None = typer.Option(None, "--spec", "-s", help="Named spec (default: active)."),
) -> None:
    """List operations of the active (or --spec) spec."""
    loaded = _load(_workspace(), spec)
    term = grep.lower() if grep else None

    table = Table(show_edge=False, pad_edge=False)
    table.add_column("Method", style="bold")
    table.add_column("Path")
    table.add_column("operationId", style="cyan")
    table.add_column("Summary", overflow="fold")
    count = 0
    for op in loaded.api.operations:
        if tag and tag not in op.tags:
            continue
        if term and not _op_matches(op, term):
            continue
        table.add_row(op.method, op.path, op.operation_id, op.summary or "")
        count += 1
    console.print(table)
    console.print(f"[dim]{count} operations[/]")


@app.command()
def show(
    operation_id: str = typer.Argument(..., help="operationId to describe."),
    spec: str | None = typer.Option(None, "--spec", "-s"),
) -> None:
    """Print an operation's parameters, body, responses, and security."""
    from clappy.tui.render import render_operation

    loaded = _load(_workspace(), spec)
    op = _operation(loaded, operation_id)
    console.print(render_operation(op, loaded.resolver))


@app.command()
def call(
    operation_id: str = typer.Argument(...),
    param: list[str] = typer.Option([], "--param", "-p", help="k=v (path or query, auto-routed)."),
    header: list[str] = typer.Option([], "--header", "-H", help="'Name: value'."),
    body: str | None = typer.Option(None, "--body", "-b", help="Inline, @file, or - for stdin."),
    server: str | None = typer.Option(None, "--server", help="Override the base URL."),
    profile: str = typer.Option("default", "--profile", help="Credential profile."),
    spec: str | None = typer.Option(None, "--spec", "-s"),
    no_auth: bool = typer.Option(False, "--no-auth", help="Do not attach stored credentials."),
    save: str | None = typer.Option(None, "--save", help="Write the response body to this file."),
) -> None:
    """Build, sign, and send a request; print the response."""
    ws = _workspace()
    name, loaded, _op, request = _prepare(
        ws, spec, operation_id, param, header, body, server, profile, sign=not no_auth
    )
    try:
        response = send(request)
    except HttpError as exc:
        _fail(f"Request failed: {exc}")
    _print_response(response)
    _record_history(name, loaded, operation_id, request, response)
    if save is not None:
        try:
            written = Path(save).write_bytes(response.content)
        except OSError as exc:
            _fail(f"Could not write response: {exc}")
        console.print(f"[dim]Saved {written} bytes to {save}[/]")


@app.command()
def export(
    operation_id: str = typer.Argument(...),
    as_: str = typer.Option("curl", "--as", help="curl or httpx."),
    param: list[str] = typer.Option([], "--param", "-p"),
    header: list[str] = typer.Option([], "--header", "-H"),
    body: str | None = typer.Option(None, "--body", "-b"),
    server: str | None = typer.Option(None, "--server"),
    profile: str = typer.Option("default", "--profile"),
    spec: str | None = typer.Option(None, "--spec", "-s"),
    no_auth: bool = typer.Option(False, "--no-auth"),
) -> None:
    """Render a request as a runnable curl or httpx snippet (does not send)."""
    ws = _workspace()
    _name, _loaded, _op, request = _prepare(
        ws, spec, operation_id, param, header, body, server, profile, sign=not no_auth
    )
    if as_ == "curl":
        console.print(to_curl(request))
    elif as_ == "httpx":
        console.print(to_httpx(request))
    else:
        _fail("--as must be 'curl' or 'httpx'.")


@app.command()
def history(
    index: int | None = typer.Argument(None, help="Show this entry in detail (1 = newest)."),
    spec: str | None = typer.Option(None, "--spec", "-s"),
    limit: int = typer.Option(20, "--limit", "-n", help="How many recent entries to list."),
    clear: bool = typer.Option(False, "--clear", help="Delete this spec's history."),
) -> None:
    """List recent calls for a spec, or show one in detail."""
    from clappy.tui.render import render_response

    ws = _workspace()
    name = spec or ws.active_name()
    if name is None:
        _fail("No active spec.")
    store = HistoryStore()
    if clear:
        store.clear(name)
        console.print(f"Cleared history for [cyan]{name}[/].")
        return

    entries = store.recent(name, limit=limit)
    if not entries:
        console.print(f"[dim]No history for {name!r}.[/]")
        return

    if index is None:
        table = Table(show_edge=False, pad_edge=False)
        table.add_column("#", justify="right")
        table.add_column("When", style="dim")
        table.add_column("Method", style="bold")
        table.add_column("Status")
        table.add_column("operationId", style="cyan")
        table.add_column("URL", overflow="fold")
        for position, entry in enumerate(entries, 1):
            color = "green" if entry.status < 400 else "red"
            table.add_row(str(position), entry.timestamp, entry.method,
                          f"[{color}]{entry.status}[/]", entry.operation_id, entry.url)
        console.print(table)
        return

    if not 1 <= index <= len(entries):
        _fail(f"No history entry #{index} (have {len(entries)}).")
    entry = entries[index - 1]
    console.print(f"[bold]{entry.method} {entry.url}[/]  [cyan]{entry.operation_id}[/]  "
                  f"[dim]{entry.timestamp}[/]")
    console.print(render_response(entry.as_response()))


@auth_app.command("set")
def auth_set(
    scheme: str = typer.Argument(..., help="Security scheme name (see `clappy show`)."),
    profile: str = typer.Option("default", "--profile"),
    spec: str | None = typer.Option(None, "--spec", "-s"),
) -> None:
    """Store a credential for a security scheme (prompts for the secret)."""
    ws = _workspace()
    loaded = _load(ws, spec)
    name = spec or ws.active_name()
    security_scheme = loaded.api.security_schemes.get(scheme)
    if security_scheme is None:
        available = ", ".join(loaded.api.security_schemes) or "none"
        _fail(f"No security scheme {scheme!r}. Available: {available}.")
    credential = _prompt_credential(security_scheme)
    try:
        save_credential(name, scheme, credential, profile=profile)
    except AuthError as exc:
        _fail(str(exc))
    ws.record_auth(name, scheme, security_scheme.type.value, profile=profile)
    console.print(f"Stored credential for [cyan]{scheme}[/] (profile [bold]{profile}[/]).")


@auth_app.command("list")
def auth_list(
    profile: str = typer.Option("default", "--profile"),
    spec: str | None = typer.Option(None, "--spec", "-s"),
) -> None:
    """List which schemes have a stored credential."""
    ws = _workspace()
    name = spec or ws.active_name()
    if name is None:
        _fail("No active spec. Run `clappy load <spec>` first.")
    recorded = ws.list_auth(name, profile=profile)
    if not recorded:
        console.print(f"[dim]No credentials stored for {name!r} (profile {profile}).[/]")
        return
    table = Table("Scheme", "Type", show_edge=False, pad_edge=False)
    for scheme_name, cred_type in sorted(recorded.items()):
        table.add_row(scheme_name, cred_type)
    console.print(table)


@auth_app.command("rm")
def auth_rm(
    scheme: str = typer.Argument(...),
    profile: str = typer.Option("default", "--profile"),
    spec: str | None = typer.Option(None, "--spec", "-s"),
) -> None:
    """Remove a stored credential."""
    ws = _workspace()
    name = spec or ws.active_name()
    if name is None:
        _fail("No active spec.")
    delete_credential(name, scheme, profile=profile)
    ws.remove_auth(name, scheme, profile=profile)
    console.print(f"Removed credential for [cyan]{scheme}[/] (profile [bold]{profile}[/]).")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _workspace() -> Workspace:
    return Workspace()


def _record_history(
    name: str | None,
    loaded: LoadedSpec,
    operation_id: str,
    request: PreparedRequest,
    response,
) -> None:
    if not name:
        return
    headers, params = sensitive_keys(loaded.api)
    HistoryStore().record(
        name,
        entry_from(operation_id, request, response,
                   sensitive_headers=frozenset(headers), sensitive_params=frozenset(params)),
    )


def _fail(message: str) -> typer.NoReturn:
    err_console.print(f"[red]Error:[/] {message}")
    raise typer.Exit(1)


def _load(ws: Workspace, spec: str | None) -> LoadedSpec:
    try:
        return ws.load(spec)
    except (WorkspaceError, SpecError) as exc:
        _fail(str(exc))


def _operation(loaded: LoadedSpec, operation_id: str) -> Operation:
    op = loaded.api.operation(operation_id)
    if op is None:
        _fail(f"No operation with id {operation_id!r}.")
    return op


def _op_matches(op: Operation, term: str) -> bool:
    return (
        term in op.label.lower()
        or term in op.operation_id.lower()
        or (op.summary is not None and term in op.summary.lower())
    )


def _prepare(
    ws: Workspace,
    spec: str | None,
    operation_id: str,
    params: list[str],
    headers: list[str],
    body: str | None,
    server: str | None,
    profile: str,
    *,
    sign: bool,
) -> tuple[str | None, LoadedSpec, Operation, PreparedRequest]:
    loaded = _load(ws, spec)
    name = spec or ws.active_name()
    op = _operation(loaded, operation_id)
    inputs = _collect_inputs(op, params, headers, body)
    base_url = _resolve_base(ws, name, loaded, server)
    request = build_request(op, base_url, inputs)
    if sign:
        _sign(name, loaded, op, request, profile)
    return name, loaded, op, request


def _collect_inputs(
    op: Operation, params: list[str], headers: list[str], body: str | None
) -> RequestInputs:
    path_names = {p.name for p in op.parameters if p.location is ParameterLocation.PATH}
    inputs = RequestInputs()
    for raw in params:
        key, value = _split(raw, "=", "--param")
        if key in path_names:
            inputs.path[key] = value
        else:
            _add_query(inputs.query, key, value)
    for raw in headers:
        separator = ":" if ":" in raw else "="
        key, value = _split(raw, separator, "--header")
        inputs.header[key.strip()] = value.strip()
    if body is not None:
        inputs.body = _read_body(body)
    return inputs


def _add_query(query: dict[str, str | list[str]], key: str, value: str) -> None:
    existing = query.get(key)
    if existing is None:
        query[key] = value
    elif isinstance(existing, list):
        existing.append(value)
    else:
        query[key] = [existing, value]


def _split(raw: str, separator: str, flag: str) -> tuple[str, str]:
    if separator not in raw:
        _fail(f"{flag} expects '{separator}'-separated key/value, got {raw!r}.")
    key, value = raw.split(separator, 1)
    return key, value


def _read_body(body: str) -> str:
    if body == "-":
        return sys.stdin.read()
    if body.startswith("@"):
        try:
            return open(body[1:], encoding="utf-8").read()
        except OSError as exc:
            _fail(f"Could not read body file: {exc}")
    return body


def _resolve_base(
    ws: Workspace, name: str | None, loaded: LoadedSpec, server: str | None
) -> str:
    chosen = server
    if chosen is None and name is not None:
        chosen = ws.get_server(name)
    if chosen is None:
        chosen = loaded.api.servers[0].url if loaded.api.servers else "/"
    try:
        return absolute_base_url(chosen, loaded.origin)
    except WorkspaceError as exc:
        _fail(str(exc))


def _sign(
    name: str | None, loaded: LoadedSpec, op: Operation, request: PreparedRequest, profile: str
) -> None:
    if not op.security or name is None:
        return
    schemes = loaded.api.security_schemes
    try:
        for requirement in op.security:
            resolved: list[tuple[str, Credential]] = []
            for scheme_name in requirement.schemes:
                credential = load_credential(name, scheme_name, profile=profile)
                if credential is None:
                    break
                resolved.append((scheme_name, credential))
            else:
                for scheme_name, credential in resolved:
                    apply(request, schemes[scheme_name], credential)
                return
    except AuthError as exc:
        err_console.print(f"[yellow]Auth warning:[/] {exc}")
        return
    err_console.print(
        "[yellow]Note:[/] no stored credentials satisfy this operation; sending "
        "unauthenticated. Use `clappy auth set <scheme>`."
    )


def _prompt_credential(security_scheme) -> Credential:
    if security_scheme.type is SecuritySchemeType.API_KEY:
        return ApiKeyCredential(value=typer.prompt("API key", hide_input=True))
    if security_scheme.type in (SecuritySchemeType.OAUTH2, SecuritySchemeType.OPEN_ID_CONNECT):
        return BearerCredential(token=typer.prompt("Access token", hide_input=True))
    if security_scheme.type is SecuritySchemeType.HTTP:
        http_scheme = (security_scheme.scheme or "").lower()
        if http_scheme == "basic":
            username = typer.prompt("Username")
            password = typer.prompt("Password", hide_input=True)
            return BasicCredential(username=username, password=password)
        return BearerCredential(token=typer.prompt("Bearer token", hide_input=True))
    _fail(f"Cannot set credentials for scheme type {security_scheme.type.value!r}.")


def _print_response(response) -> None:
    color = "green" if response.ok else "red"
    console.print(
        f"[{color}]HTTP {response.status_code} {response.reason_phrase}[/]  "
        f"[dim]({response.elapsed_seconds * 1000:.0f} ms)[/]"
    )
    content_type = response.content_type
    if content_type:
        console.print(f"[dim]Content-Type: {content_type}[/]")
    text = response.text
    if not text:
        return
    if content_type and "json" in content_type:
        try:
            console.print(JSON(text))
            return
        except ValueError:
            pass
    console.print(text[:_BODY_PREVIEW_LIMIT])


if __name__ == "__main__":
    app()
