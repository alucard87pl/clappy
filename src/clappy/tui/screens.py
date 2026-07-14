"""Modal screens for the TUI."""

from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from clappy.core.auth import (
    AuthError,
    credential_from_value,
    load_credential,
    save_credential,
)
from clappy.core.spec.model import Api
from clappy.tui.render import auth_hint


class AuthScreen(ModalScreen[bool]):
    """Enter and persist credentials for a spec's security schemes.

    Secrets are written to the OS keychain via :mod:`clappy.core.auth.store`, keyed by the
    spec's identity so the CLI and TUI share them. Dismisses ``True`` if anything was saved.
    """

    CSS = """
    AuthScreen { align: center middle; }
    #auth-dialog {
        width: 72; max-width: 90%; height: auto; max-height: 80%;
        padding: 1 2; border: thick $panel; background: $surface;
    }
    #auth-title { text-style: bold; margin: 0 0 1 0; }
    #auth-body { height: auto; max-height: 20; }
    #auth-body Label { margin: 1 0 0 0; color: $text-muted; }
    #auth-buttons { height: auto; margin: 1 0 0 0; align-horizontal: right; }
    #auth-buttons Button { margin: 0 0 0 2; }
    """

    def __init__(self, api: Api, identity: str, *, profile: str = "default") -> None:
        super().__init__()
        self._api = api
        self._identity = identity
        self._profile = profile
        self._fields: list[tuple[str, Input]] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="auth-dialog"):
            yield Label(f"Credentials · {self._identity} · profile {self._profile}",
                        id="auth-title")
            with VerticalScroll(id="auth-body"):
                if not self._api.security_schemes:
                    yield Static("This API declares no security schemes.")
                for name, scheme in self._api.security_schemes.items():
                    status = " [green](stored)[/]" if self._is_stored(name) else ""
                    yield Label(f"{name} — {auth_hint(scheme)}{status}")
                    field = Input(password=True, placeholder=auth_hint(scheme))
                    self._fields.append((name, field))
                    yield field
            with Horizontal(id="auth-buttons"):
                yield Button("Save", id="auth-save", variant="primary")
                yield Button("Cancel", id="auth-cancel")

    def _is_stored(self, scheme_name: str) -> bool:
        try:
            return load_credential(self._identity, scheme_name, profile=self._profile) is not None
        except AuthError:
            return False

    @on(Button.Pressed, "#auth-cancel")
    def _cancel(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed, "#auth-save")
    def _save(self) -> None:
        saved = 0
        for name, field in self._fields:
            value = field.value.strip()
            if not value:
                continue
            scheme = self._api.security_schemes[name]
            try:
                credential = credential_from_value(scheme, value)
                save_credential(self._identity, name, credential, profile=self._profile)
            except AuthError as exc:
                self.notify(str(exc), title="Could not save", severity="error", timeout=8)
                return
            saved += 1
        if saved:
            self.notify(f"Saved {saved} credential(s).")
        self.dismiss(bool(saved))
