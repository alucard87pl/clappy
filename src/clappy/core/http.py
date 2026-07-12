"""The HTTP layer: a :class:`PreparedRequest` value, an :class:`HttpResponse`, and thin
``send``/``asend`` wrappers over httpx.

``PreparedRequest`` is intentionally mutable and transport-agnostic: the request builder
produces one, auth injection mutates it (adds a header/query/cookie), export renders it,
and ``send`` finally puts it on the wire. Keeping it a plain data object (rather than an
httpx request) means auth and export never depend on the transport.
"""

from __future__ import annotations

import json as _json
from dataclasses import dataclass, field
from typing import Any

import httpx

DEFAULT_TIMEOUT = 30.0


class HttpError(Exception):
    """A request could not be completed at the transport level (DNS, TLS, timeout…)."""


@dataclass(slots=True)
class PreparedRequest:
    """A fully-resolved HTTP request, ready to sign, export, or send."""

    method: str
    url: str
    params: list[tuple[str, str]] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    cookies: dict[str, str] = field(default_factory=dict)
    content: bytes | None = None

    @property
    def body_text(self) -> str | None:
        if self.content is None:
            return None
        return self.content.decode("utf-8", errors="replace")


@dataclass(slots=True)
class HttpResponse:
    """A captured HTTP response, decoupled from httpx."""

    status_code: int
    reason_phrase: str
    headers: list[tuple[str, str]]
    content: bytes
    elapsed_seconds: float
    url: str

    @classmethod
    def _from_httpx(cls, response: httpx.Response) -> HttpResponse:
        return cls(
            status_code=response.status_code,
            reason_phrase=response.reason_phrase,
            headers=list(response.headers.items()),
            content=response.content,
            elapsed_seconds=response.elapsed.total_seconds(),
            url=str(response.url),
        )

    @property
    def ok(self) -> bool:
        return self.status_code < 400

    @property
    def content_type(self) -> str | None:
        for name, value in self.headers:
            if name.lower() == "content-type":
                return value
        return None

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return _json.loads(self.content)


def send(
    request: PreparedRequest,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    verify: bool = True,
    follow_redirects: bool = True,
) -> HttpResponse:
    """Send ``request`` synchronously and capture the response."""
    try:
        with httpx.Client(
            timeout=timeout, verify=verify, follow_redirects=follow_redirects
        ) as client:
            response = client.request(**_httpx_kwargs(request))
    except httpx.HTTPError as exc:
        raise HttpError(str(exc)) from exc
    return HttpResponse._from_httpx(response)


async def asend(
    request: PreparedRequest,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    verify: bool = True,
    follow_redirects: bool = True,
) -> HttpResponse:
    """Send ``request`` asynchronously (used from the Textual event loop)."""
    try:
        async with httpx.AsyncClient(
            timeout=timeout, verify=verify, follow_redirects=follow_redirects
        ) as client:
            response = await client.request(**_httpx_kwargs(request))
    except httpx.HTTPError as exc:
        raise HttpError(str(exc)) from exc
    return HttpResponse._from_httpx(response)


def _httpx_kwargs(request: PreparedRequest) -> dict[str, Any]:
    return {
        "method": request.method,
        "url": request.url,
        "params": request.params or None,
        "headers": request.headers or None,
        "cookies": request.cookies or None,
        "content": request.content,
    }
