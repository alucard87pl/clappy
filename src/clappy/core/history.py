"""Per-spec request/response history, persisted as JSONL under the config dir.

Each ``call`` (CLI) or send (TUI) appends one line to ``<config>/history/<name>.jsonl``.
Credentials are **not** written: known auth headers/params (Authorization, Cookie, and a
spec's apiKey names) are redacted before recording.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from clappy.core.http import HttpResponse, PreparedRequest
from clappy.core.spec.model import Api, ApiKeyLocation, SecuritySchemeType
from clappy.core.workspace import default_root

_ALWAYS_REDACT_HEADERS = {"authorization", "cookie", "proxy-authorization"}
_MAX_HISTORY_BODY = 100_000
_REDACTED = "***redacted***"


@dataclass(slots=True)
class HistoryEntry:
    timestamp: str
    operation_id: str
    method: str
    url: str
    status: int
    elapsed_ms: float
    request: dict[str, Any]
    response: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HistoryEntry:
        return cls(**data)

    def as_response(self) -> HttpResponse:
        """Reconstruct an :class:`HttpResponse` for re-rendering a stored call."""
        response = self.response
        return HttpResponse(
            status_code=int(response.get("status", self.status)),
            reason_phrase=response.get("reason", ""),
            headers=[(name, value) for name, value in response.get("headers", [])],
            content=str(response.get("body", "")).encode("utf-8"),
            elapsed_seconds=self.elapsed_ms / 1000.0,
            url=self.url,
        )


class HistoryStore:
    """Reads and appends per-spec history under ``<config>/history``."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or default_root()) / "history"

    def _path(self, name: str) -> Path:
        return self.root / f"{name}.jsonl"

    def record(self, name: str, entry: HistoryEntry) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with self._path(name).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry.to_dict()) + "\n")

    def recent(self, name: str, limit: int = 20) -> list[HistoryEntry]:
        """Return up to ``limit`` most recent entries, newest first."""
        path = self._path(name)
        if not path.exists():
            return []
        entries: list[HistoryEntry] = []
        for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(HistoryEntry.from_dict(json.loads(line)))
            except (ValueError, TypeError):
                continue
        entries.reverse()
        return entries

    def clear(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)


def sensitive_keys(api: Api) -> tuple[set[str], set[str]]:
    """Header names (lower-cased) and query-param names that hold credentials."""
    headers = set(_ALWAYS_REDACT_HEADERS)
    params: set[str] = set()
    for scheme in api.security_schemes.values():
        if scheme.type is SecuritySchemeType.API_KEY and scheme.parameter_name:
            if scheme.location is ApiKeyLocation.QUERY:
                params.add(scheme.parameter_name)
            elif scheme.location is ApiKeyLocation.COOKIE:
                headers.add("cookie")
            else:
                headers.add(scheme.parameter_name.lower())
    return headers, params


def entry_from(
    operation_id: str,
    request: PreparedRequest,
    response: HttpResponse,
    *,
    sensitive_headers: frozenset[str] = frozenset(),
    sensitive_params: frozenset[str] = frozenset(),
) -> HistoryEntry:
    """Build a redacted :class:`HistoryEntry` from a sent request and its response."""
    redact_headers = _ALWAYS_REDACT_HEADERS | {h.lower() for h in sensitive_headers}
    headers = {
        name: (_REDACTED if name.lower() in redact_headers else value)
        for name, value in request.headers.items()
    }
    params = [
        (name, _REDACTED if name in sensitive_params else value)
        for name, value in request.params
    ]
    return HistoryEntry(
        timestamp=datetime.now(UTC).isoformat(timespec="seconds"),
        operation_id=operation_id,
        method=request.method,
        url=response.url or request.url,
        status=response.status_code,
        elapsed_ms=round(response.elapsed_seconds * 1000, 1),
        request={
            "method": request.method,
            "url": request.url,
            "params": params,
            "headers": headers,
            "body": request.body_text,
        },
        response={
            "status": response.status_code,
            "reason": response.reason_phrase,
            "headers": response.headers,
            "content_type": response.content_type,
            "body": response.text[:_MAX_HISTORY_BODY],
        },
    )
