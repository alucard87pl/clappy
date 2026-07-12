"""The clappy Textual application — browse *and* send.

Left: a searchable endpoint tree. Right: a tabbed pane —
  Info      the operation's parameters, body schema, responses, security
  Request   a form (server + per-parameter inputs + JSON body + inline auth) and Send
  Response  the status, headers, and body of the last call

Everything runs on ``clappy.core``: the same builder, auth injection, and HTTP client the
CLI uses, so the TUI is a thin presentation layer with no request logic of its own.
"""

from __future__ import annotations

import asyncio

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
    Tree,
)

from clappy.core.auth import (
    ApiKeyCredential,
    AuthError,
    BasicCredential,
    BearerCredential,
    Credential,
    apply,
)
from clappy.core.http import HttpError, HttpResponse, asend
from clappy.core.request import BuildError, RequestInputs, build_request
from clappy.core.spec import LoadedSpec, load_spec
from clappy.core.spec.errors import SpecError
from clappy.core.spec.model import Operation, ParameterLocation, SecurityScheme, SecuritySchemeType
from clappy.core.workspace import WorkspaceError, absolute_base_url
from clappy.tui.render import body_skeleton, render_operation, render_response, schema_type

DEFAULT_SPEC = "https://petstore3.swagger.io/api/v3/openapi.json"

_PLACEHOLDER = "OpenAPI 3.x spec URL or file path — press Enter to load"
_WELCOME = (
    "Load a spec above (the field is prefilled with the Swagger Petstore — just press "
    "Enter),\nthen pick an operation on the left to inspect and send it."
)


class ClappyApp(App[None]):
    """Browse any OpenAPI 3.x spec from the terminal, and send requests."""

    TITLE = "clappy"
    SUB_TITLE = "OpenAPI 3.x client"

    CSS = """
    #loadbar { height: 3; padding: 0 1; }
    #source { width: 1fr; }
    #body { height: 1fr; }
    #sidebar { width: 46; border-right: solid $panel; }
    #filter { height: 3; }
    #endpoints { height: 1fr; }
    #tabs { width: 1fr; }
    #detail { padding: 1 2; }
    #form { padding: 1 2; }
    #response { padding: 1 2; }
    .section { margin: 1 0 0 0; text-style: bold; }
    .field-label { color: $text-muted; }
    #req-body { height: 12; }
    #send { margin: 1 0 0 0; }
    """

    BINDINGS = [
        ("l", "focus_source", "Load spec"),
        ("/", "focus_filter", "Filter"),
        ("ctrl+s", "send", "Send"),
        ("r", "reload", "Reload"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, initial_spec: str | None = None) -> None:
        super().__init__()
        self.loaded: LoadedSpec | None = None
        self.current_operation: Operation | None = None
        self.last_response: HttpResponse | None = None
        self._initial_spec = initial_spec
        self._filter = ""
        # Form-widget references, rebuilt whenever an operation is selected.
        self._server_input: Input | None = None
        self._body_input: TextArea | None = None
        self._param_inputs: dict[tuple[str, str], Input] = {}
        self._auth_inputs: dict[str, Input] = {}

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="loadbar"):
            yield Input(value=self._initial_spec or DEFAULT_SPEC, placeholder=_PLACEHOLDER,
                        id="source")
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                yield Input(placeholder="Filter endpoints (path, name, tag)…", id="filter")
                yield Tree("No spec loaded", id="endpoints")
            with TabbedContent(id="tabs"):
                with TabPane("Info", id="tab-info"):
                    yield VerticalScroll(Static(_WELCOME, id="detail"))
                with TabPane("Request", id="tab-request"):
                    yield VerticalScroll(Static("Select an operation.", id="form-empty"),
                                         id="form")
                with TabPane("Response", id="tab-response"):
                    yield VerticalScroll(Static("No response yet.", id="response"))
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#source", Input).focus()
        if self._initial_spec:
            self.run_worker(self._load(self._initial_spec), exclusive=True)

    # -- actions -----------------------------------------------------------

    def action_focus_source(self) -> None:
        self.query_one("#source", Input).focus()

    def action_focus_filter(self) -> None:
        self.query_one("#filter", Input).focus()

    async def action_reload(self) -> None:
        await self._load(self.query_one("#source", Input).value)

    async def action_send(self) -> None:
        await self._send()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "source":
            await self._load(event.value)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter":
            self._filter = event.value
            if self.loaded is not None:
                self._populate_tree()

    async def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        operation = event.node.data
        if isinstance(operation, Operation):
            await self._show_operation(operation)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "send":
            await self._send()

    # -- loading + browsing ------------------------------------------------

    async def _load(self, source: str) -> None:
        source = source.strip()
        if not source:
            return
        try:
            loaded = await asyncio.to_thread(load_spec, source)
        except SpecError as exc:
            self.notify(str(exc), title="Could not load spec", severity="error", timeout=8)
            return
        self.loaded = loaded
        self._populate_tree()
        api = loaded.api
        self.notify(f"Loaded “{api.title}” — {len(api.operations)} operations")

    def _populate_tree(self) -> None:
        assert self.loaded is not None
        api = self.loaded.api
        tree = self.query_one("#endpoints", Tree)
        tree.clear()

        term = self._filter.strip().lower()
        shown = 0
        for tag, operations in sorted(api.by_tag().items()):
            matches = [op for op in operations if _matches(op, term)]
            if not matches:
                continue
            shown += len(matches)
            tag_node = tree.root.add(f"{tag}  ({len(matches)})", expand=True)
            for operation in sorted(matches, key=lambda op: op.path):
                tag_node.add_leaf(operation.label, data=operation)

        counted = f"{shown} ops" if not term else f"{shown} of {len(api.operations)} ops"
        tree.root.set_label(f"{api.title}  ·  {counted}")
        tree.root.expand()

    async def _show_operation(self, operation: Operation) -> None:
        self.current_operation = operation
        resolver = self.loaded.resolver if self.loaded is not None else None
        self.query_one("#detail", Static).update(render_operation(operation, resolver))
        form = self.query_one("#form", VerticalScroll)
        await form.remove_children()
        await form.mount(*self._build_form(operation))

    # -- request form ------------------------------------------------------

    def _build_form(self, operation: Operation) -> list:
        self._param_inputs = {}
        self._auth_inputs = {}
        self._body_input = None

        widgets: list = [Label(operation.label, classes="section")]

        widgets.append(Label("Server", classes="field-label"))
        self._server_input = Input(value=self._default_base(operation), id="req-server")
        widgets.append(self._server_input)

        if operation.parameters:
            widgets.append(Label("Parameters", classes="section"))
            for param in operation.parameters:
                mark = " *" if param.required else ""
                widgets.append(Label(
                    f"{param.name} ({param.location.value}){mark}  [{schema_type(param.schema)}]",
                    classes="field-label",
                ))
                field = Input(value=_param_default(param), placeholder=param.name)
                self._param_inputs[(param.location.value, param.name)] = field
                widgets.append(field)

        if operation.request_body is not None:
            media = operation.request_body.select()
            media_type = media.media_type if media else "application/json"
            widgets.append(Label(f"Body ({media_type})", classes="section"))
            skeleton = ""
            if media is not None and self.loaded is not None:
                skeleton = body_skeleton(media.schema, self.loaded.resolver)
            self._body_input = TextArea(skeleton, id="req-body")
            widgets.append(self._body_input)

        schemes = _applicable_schemes(operation)
        if schemes and self.loaded is not None:
            widgets.append(Label("Auth", classes="section"))
            for name in schemes:
                scheme = self.loaded.api.security_schemes.get(name)
                hint = _auth_hint(scheme)
                widgets.append(Label(f"{name} — {hint}", classes="field-label"))
                field = Input(password=True, placeholder=hint)
                self._auth_inputs[name] = field
                widgets.append(field)

        widgets.append(Button("Send", id="send", variant="primary"))
        return widgets

    def _default_base(self, operation: Operation) -> str:
        assert self.loaded is not None
        servers = operation.servers or self.loaded.api.servers
        server = servers[0].url if servers else "/"
        try:
            return absolute_base_url(server, self.loaded.origin)
        except WorkspaceError:
            return server  # relative + non-URL origin: let the user complete it

    # -- sending -----------------------------------------------------------

    async def _send(self) -> None:
        if self.current_operation is None or self.loaded is None:
            self.notify("Select an operation first.", severity="warning")
            return
        try:
            request = self._build_from_form()
        except (BuildError, WorkspaceError, AuthError, ValueError) as exc:
            self.notify(str(exc), title="Cannot send", severity="error", timeout=8)
            return
        self.query_one("#response", Static).update("Sending…")
        self.query_one("#tabs", TabbedContent).active = "tab-response"
        self.run_worker(self._dispatch(request), exclusive=True)

    def _build_from_form(self):
        assert self.current_operation is not None and self.loaded is not None
        operation = self.current_operation
        server = (self._server_input.value.strip() if self._server_input else "") or "/"
        base_url = absolute_base_url(server, self.loaded.origin)

        inputs = RequestInputs()
        for (location, name), field in self._param_inputs.items():
            value = field.value.strip()
            if not value:
                continue
            if location == ParameterLocation.PATH.value:
                inputs.path[name] = value
            elif location == ParameterLocation.QUERY.value:
                _add_query(inputs.query, name, value)
            elif location == ParameterLocation.HEADER.value:
                inputs.header[name] = value
            elif location == ParameterLocation.COOKIE.value:
                inputs.cookie[name] = value

        if self._body_input is not None:
            text = self._body_input.text.strip()
            if text:
                inputs.body = text

        request = build_request(operation, base_url, inputs)

        for name, field in self._auth_inputs.items():
            value = field.value.strip()
            if not value:
                continue
            scheme = self.loaded.api.security_schemes[name]
            apply(request, scheme, _credential_for_scheme(scheme, value))
        return request

    async def _dispatch(self, request) -> None:
        try:
            response = await asend(request)
        except HttpError as exc:
            self.query_one("#response", Static).update(f"[red]Request failed:[/] {exc}")
            self.notify(str(exc), title="Request failed", severity="error", timeout=8)
            return
        self.last_response = response
        self.query_one("#response", Static).update(render_response(response))


def _matches(operation: Operation, term: str) -> bool:
    if not term:
        return True
    return (
        term in operation.label.lower()
        or term in operation.operation_id.lower()
        or any(term in tag.lower() for tag in operation.tags)
        or (operation.summary is not None and term in operation.summary.lower())
    )


def _add_query(query: dict[str, str | list[str]], key: str, value: str) -> None:
    existing = query.get(key)
    if existing is None:
        query[key] = value
    elif isinstance(existing, list):
        existing.append(value)
    else:
        query[key] = [existing, value]


def _param_default(param) -> str:
    if param.example is not None:
        return str(param.example)
    if isinstance(param.schema, dict) and "default" in param.schema:
        return str(param.schema["default"])
    return ""


def _applicable_schemes(operation: Operation) -> list[str]:
    names: dict[str, None] = {}
    for requirement in operation.security:
        for name in requirement.schemes:
            names.setdefault(name, None)
    return list(names)


def _auth_hint(scheme: SecurityScheme | None) -> str:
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


def _credential_for_scheme(scheme: SecurityScheme, value: str) -> Credential:
    if scheme.type is SecuritySchemeType.API_KEY:
        return ApiKeyCredential(value=value)
    if scheme.type in (SecuritySchemeType.OAUTH2, SecuritySchemeType.OPEN_ID_CONNECT):
        return BearerCredential(token=value)
    if scheme.type is SecuritySchemeType.HTTP:
        if (scheme.scheme or "").lower() == "basic":
            if ":" not in value:
                raise ValueError("Basic auth expects 'username:password'.")
            username, password = value.split(":", 1)
            return BasicCredential(username=username, password=password)
        return BearerCredential(token=value)
    raise ValueError(f"Cannot build a credential for scheme type {scheme.type.value!r}.")


def run(initial_spec: str | None = None) -> None:
    ClappyApp(initial_spec).run()
