"""The clappy Textual application — browse *and* send.

Left: a searchable endpoint tree. Right: a tabbed pane —
  Info      the operation's parameters, body schema, responses, security
  Request   a form (server selector + per-parameter inputs + JSON body) and Send
  Response  the status, headers, and body of the last call

Credentials are managed in a modal (``a`` / command palette) and stored in the OS keychain,
so the TUI reuses saved auth the same way the CLI does. Everything runs on ``clappy.core``:
the same builder, auth injection, and HTTP client the CLI uses.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

from textual.app import App, ComposeResult, SystemCommand
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    ListItem,
    ListView,
    Select,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
    Tree,
)

from clappy.core.auth import AuthError, apply, load_credential
from clappy.core.history import HistoryEntry, HistoryStore, entry_from, sensitive_keys
from clappy.core.http import HttpError, HttpResponse, asend
from clappy.core.request import BuildError, RequestInputs, build_request, to_curl
from clappy.core.spec import LoadedSpec, load_spec
from clappy.core.spec.errors import SpecError
from clappy.core.spec.model import Operation, ParameterLocation
from clappy.core.workspace import (
    WorkspaceError,
    absolute_base_url,
    expand_server_url,
    spec_identity,
)
from clappy.tui.render import (
    auth_hint,
    body_skeleton,
    render_operation,
    render_response,
    schema_type,
)
from clappy.tui.screens import AuthScreen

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
        ("a", "auth", "Auth"),
        ("ctrl+s", "send", "Send"),
        ("ctrl+o", "save_response", "Save resp"),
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
        self._history = HistoryStore()
        self._history_entries: list[HistoryEntry] = []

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
                with TabPane("History", id="tab-history"):
                    yield ListView(id="history-list")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#source", Input).focus()
        if self._initial_spec:
            self.run_worker(self._load(self._initial_spec), exclusive=True)

    # -- command palette ---------------------------------------------------

    def get_system_commands(self, screen: Screen):
        yield from super().get_system_commands(screen)
        yield SystemCommand("Load spec", "Focus the spec load field", self.action_focus_source)
        yield SystemCommand("Filter endpoints", "Focus the endpoint filter",
                            self.action_focus_filter)
        if self.loaded is not None:
            yield SystemCommand("Set auth…", "Manage credentials for this spec",
                                lambda: self.run_worker(self._open_auth()))
        if self.current_operation is not None:
            yield SystemCommand("Send request", "Send the current request",
                                lambda: self.run_worker(self._send()))
            yield SystemCommand("Copy request as curl", "Copy the built request to the clipboard",
                                self._copy_curl)
        if self.last_response is not None:
            yield SystemCommand("Save response", "Write the last response body to a file",
                                self._save_response)

    # -- actions -----------------------------------------------------------

    def action_focus_source(self) -> None:
        self.query_one("#source", Input).focus()

    def action_focus_filter(self) -> None:
        self.query_one("#filter", Input).focus()

    async def action_reload(self) -> None:
        await self._load(self.query_one("#source", Input).value)

    async def action_send(self) -> None:
        await self._send()

    async def action_auth(self) -> None:
        await self._open_auth()

    def action_save_response(self) -> None:
        self._save_response()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "source":
            await self._load(event.value)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter":
            self._filter = event.value
            if self.loaded is not None:
                self._populate_tree()

    def on_select_changed(self, event: Select.Changed) -> None:
        if (
            event.select.id == "server-select"
            and self._server_input is not None
            and event.value is not Select.BLANK
        ):
            self._server_input.value = str(event.value)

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
        self._refresh_history()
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
        assert self.loaded is not None
        self._param_inputs = {}
        self._body_input = None

        widgets: list = [Label(operation.label, classes="section")]
        widgets.extend(self._server_widgets(operation))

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
            if media is not None:
                skeleton = body_skeleton(media.schema, self.loaded.resolver)
            self._body_input = TextArea(skeleton, id="req-body")
            widgets.append(self._body_input)

        widgets.extend(self._auth_status_widgets(operation))
        widgets.append(Button("Send", id="send", variant="primary"))
        return widgets

    def _server_widgets(self, operation: Operation) -> list:
        assert self.loaded is not None
        servers = operation.servers or self.loaded.api.servers
        options: list[tuple[str, str]] = []
        for server in servers:
            raw = expand_server_url(server)
            try:
                url = absolute_base_url(raw, self.loaded.origin)
            except WorkspaceError:
                url = raw  # relative + non-URL origin: let the user complete it
            options.append((server.description or url, url))
        default = options[0][1] if options else "/"

        widgets: list = [Label("Server", classes="field-label")]
        if len(options) > 1:
            widgets.append(Select(options, value=default, allow_blank=False, id="server-select"))
        self._server_input = Input(value=default, id="req-server")
        widgets.append(self._server_input)
        return widgets

    def _auth_status_widgets(self, operation: Operation) -> list:
        assert self.loaded is not None
        schemes = _applicable_schemes(operation)
        if not schemes:
            return []
        identity = spec_identity(self.loaded)
        widgets: list = [Label("Auth", classes="section")]
        for name in schemes:
            scheme = self.loaded.api.security_schemes.get(name)
            state = "[green]stored[/]" if _cred_stored(identity, name) else "[yellow]not set[/]"
            widgets.append(Label(f"{name} — {auth_hint(scheme)} · {state}", classes="field-label"))
        widgets.append(Label("Press [b]a[/] to set credentials.", classes="field-label"))
        return widgets

    # -- auth modal --------------------------------------------------------

    async def _open_auth(self) -> None:
        if self.loaded is None:
            self.notify("Load a spec first.", severity="warning")
            return
        identity = spec_identity(self.loaded)
        saved = await self.push_screen_wait(AuthScreen(self.loaded.api, identity))
        if saved and self.current_operation is not None:
            await self._show_operation(self.current_operation)  # refresh stored/not-set state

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
        self._sign(request)
        return request

    def _sign(self, request) -> None:
        operation = self.current_operation
        if operation is None or not operation.security or self.loaded is None:
            return
        identity = spec_identity(self.loaded)
        schemes = self.loaded.api.security_schemes
        try:
            for requirement in operation.security:
                resolved = []
                for name in requirement.schemes:
                    credential = load_credential(identity, name)
                    if credential is None:
                        break
                    resolved.append((name, credential))
                else:
                    for name, credential in resolved:
                        apply(request, schemes[name], credential)
                    return
        except AuthError as exc:
            self.notify(f"Auth: {exc}", severity="warning")

    def _save_response(self) -> None:
        if self.last_response is None:
            self.notify("No response to save yet.", severity="warning")
            return
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = Path.cwd() / f"clappy-response-{stamp}.{_extension(self.last_response.content_type)}"
        try:
            path.write_bytes(self.last_response.content)
        except OSError as exc:
            self.notify(str(exc), title="Could not save", severity="error")
            return
        self.notify(f"Saved response to {path}")

    def _copy_curl(self) -> None:
        if self.current_operation is None:
            self.notify("Select an operation first.", severity="warning")
            return
        try:
            request = self._build_from_form()
        except (BuildError, WorkspaceError, AuthError, ValueError) as exc:
            self.notify(str(exc), title="Cannot build request", severity="error")
            return
        self.copy_to_clipboard(to_curl(request))
        self.notify("Copied request as curl to the clipboard.")

    async def _dispatch(self, request) -> None:
        try:
            response = await asend(request)
        except HttpError as exc:
            self.query_one("#response", Static).update(f"[red]Request failed:[/] {exc}")
            self.notify(str(exc), title="Request failed", severity="error", timeout=8)
            return
        self.last_response = response
        self.query_one("#response", Static).update(render_response(response))
        self._record_history(request, response)

    # -- history -----------------------------------------------------------

    def _record_history(self, request, response: HttpResponse) -> None:
        if self.loaded is None or self.current_operation is None:
            return
        headers, params = sensitive_keys(self.loaded.api)
        self._history.record(
            spec_identity(self.loaded),
            entry_from(self.current_operation.operation_id, request, response,
                       sensitive_headers=frozenset(headers), sensitive_params=frozenset(params)),
        )
        self._refresh_history()

    def _refresh_history(self) -> None:
        if self.loaded is None:
            return
        self._history_entries = self._history.recent(spec_identity(self.loaded), limit=50)
        history_list = self.query_one("#history-list", ListView)
        history_list.clear()
        for entry in self._history_entries:
            history_list.append(
                ListItem(Label(f"{entry.method} {entry.status}  {entry.operation_id}  {entry.url}"))
            )

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id != "history-list":
            return
        index = event.list_view.index
        if index is None or index >= len(self._history_entries):
            return
        entry = self._history_entries[index]
        self.query_one("#response", Static).update(render_response(entry.as_response()))
        self.query_one("#tabs", TabbedContent).active = "tab-response"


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


def _extension(content_type: str | None) -> str:
    ct = (content_type or "").lower()
    if "json" in ct:
        return "json"
    if "xml" in ct:
        return "xml"
    if "html" in ct:
        return "html"
    if "text/" in ct:
        return "txt"
    return "bin"


def _cred_stored(identity: str, scheme_name: str) -> bool:
    try:
        return load_credential(identity, scheme_name) is not None
    except AuthError:
        return False


def run(initial_spec: str | None = None) -> None:
    ClappyApp(initial_spec).run()
