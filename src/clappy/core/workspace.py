"""The on-disk workspace: cached specs, the active spec, and per-spec settings.

This is what makes the CLI stateful — ``clappy load X`` caches the normalized spec and marks
it active, so a later ``clappy ls`` / ``clappy call`` operates on it without re-fetching.
Secrets never live here (they go to the OS keychain via :mod:`clappy.core.auth.store`); the
config only records *which* schemes have a credential so ``auth list`` can report them.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import tomlkit

from clappy.core.spec import LoadedSpec, load_spec
from clappy.core.spec.model import Server

_ENV_DIR = "CLAPPY_CONFIG_DIR"


class WorkspaceError(Exception):
    """A workspace operation failed (unknown spec, no active spec, …)."""


@dataclass(frozen=True, slots=True)
class SpecRef:
    """A cached spec's non-secret metadata."""

    name: str
    origin: str | None
    server: str | None
    active: bool


def default_root() -> Path:
    override = os.environ.get(_ENV_DIR)
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "clappy"


def slugify(text: str) -> str:
    slug = re.sub(r"[^0-9A-Za-z]+", "-", text).strip("-").lower()
    return slug[:48] or "spec"


def spec_identity(loaded: LoadedSpec) -> str:
    """A stable keychain identity for a loaded spec.

    Matches the default name the CLI caches under (``slugify(title)``), so credentials
    stored from the TUI and the CLI line up when the spec was loaded without an explicit
    name.
    """
    return slugify(loaded.api.title)


class Workspace:
    """Reads and writes the clappy workspace under a config directory."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or default_root()
        self.config_file = self.root / "config.toml"
        self.specs_dir = self.root / "specs"

    # -- persistence -------------------------------------------------------

    def _read(self) -> dict[str, Any]:
        if not self.config_file.exists():
            return {"workspace": {}, "specs": {}}
        data = tomlkit.parse(self.config_file.read_text(encoding="utf-8"))
        plain = json.loads(json.dumps(data))  # unwrap tomlkit types to plain dict
        plain.setdefault("workspace", {})
        plain.setdefault("specs", {})
        return plain

    def _write(self, data: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text(tomlkit.dumps(data), encoding="utf-8")

    # -- specs -------------------------------------------------------------

    def save(
        self, loaded: LoadedSpec, *, name: str | None = None, make_active: bool = True
    ) -> str:
        """Cache a loaded spec and record it; returns the name it was stored under."""
        name = name or slugify(loaded.api.title)
        self.specs_dir.mkdir(parents=True, exist_ok=True)
        (self.specs_dir / f"{name}.json").write_text(
            json.dumps(loaded.raw), encoding="utf-8"
        )
        data = self._read()
        entry = data["specs"].get(name, {})
        if loaded.origin:  # TOML has no null; only persist keys with values
            entry["origin"] = loaded.origin
        data["specs"][name] = entry
        if make_active:
            data["workspace"]["active"] = name
        self._write(data)
        return name

    def load(self, name: str | None = None) -> LoadedSpec:
        """Load a cached spec by name (or the active one) from disk."""
        name = name or self.active_name()
        if name is None:
            raise WorkspaceError("No active spec. Run `clappy load <spec>` first.")
        path = self.specs_dir / f"{name}.json"
        if not path.exists():
            raise WorkspaceError(f"Unknown spec {name!r}. Run `clappy load <spec>` first.")
        raw = json.loads(path.read_text(encoding="utf-8"))
        # Already validated when first loaded; skip re-validation for speed.
        loaded = load_spec(raw, validate=False)
        origin = self._read()["specs"].get(name, {}).get("origin")
        return LoadedSpec(api=loaded.api, resolver=loaded.resolver, raw=loaded.raw, origin=origin)

    def active_name(self) -> str | None:
        return self._read()["workspace"].get("active")

    def set_active(self, name: str) -> None:
        data = self._read()
        if name not in data["specs"]:
            raise WorkspaceError(f"Unknown spec {name!r}.")
        data["workspace"]["active"] = name
        self._write(data)

    def list_specs(self) -> list[SpecRef]:
        data = self._read()
        active = data["workspace"].get("active")
        return [
            SpecRef(name=name, origin=entry.get("origin"), server=entry.get("server"),
                    active=(name == active))
            for name, entry in sorted(data["specs"].items())
        ]

    def get_server(self, name: str) -> str | None:
        return self._read()["specs"].get(name, {}).get("server")

    def set_server(self, name: str, server: str | None) -> None:
        data = self._read()
        if name not in data["specs"]:
            raise WorkspaceError(f"Unknown spec {name!r}.")
        if server is None:
            data["specs"][name].pop("server", None)
        else:
            data["specs"][name]["server"] = server
        self._write(data)

    # -- auth metadata (secrets live in the keychain, not here) -----------

    def record_auth(
        self, name: str, scheme: str, cred_type: str, *, profile: str = "default"
    ) -> None:
        data = self._read()
        entry = data["specs"].setdefault(name, {})
        auth = entry.setdefault("auth", {})
        auth.setdefault(profile, {})[scheme] = cred_type
        self._write(data)

    def list_auth(self, name: str, *, profile: str = "default") -> dict[str, str]:
        entry = self._read()["specs"].get(name, {})
        return dict(entry.get("auth", {}).get(profile, {}))

    def remove_auth(self, name: str, scheme: str, *, profile: str = "default") -> None:
        data = self._read()
        auth = data["specs"].get(name, {}).get("auth", {}).get(profile, {})
        auth.pop(scheme, None)
        self._write(data)


def expand_server_url(server: Server) -> str:
    """Substitute a server's ``{variable}`` placeholders with their declared defaults."""
    url = server.url
    for name, variable in server.variables.items():
        url = url.replace("{" + name + "}", variable.default)
    return url


def absolute_base_url(server: str, origin: str | None) -> str:
    """Resolve a possibly-relative server URL to an absolute base URL.

    OpenAPI servers are often relative (e.g. Petstore's ``/api/v3``); combine such a path
    with the scheme+host the spec was fetched from.
    """
    if server.startswith(("http://", "https://")):
        return server
    if origin and origin.startswith(("http://", "https://")):
        parsed = urlparse(origin)
        return f"{parsed.scheme}://{parsed.netloc}" + server
    raise WorkspaceError(
        f"Server URL {server!r} is relative and the spec's origin is not a URL; "
        "pass an absolute --server."
    )
