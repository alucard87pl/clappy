"""Render a :class:`~clappy.core.http.PreparedRequest` as a copy-pasteable snippet.

Exports run against the *signed* request, so whatever auth was applied shows up in the
output — handy for reproducing a call outside clappy.
"""

from __future__ import annotations

from shlex import quote
from urllib.parse import urlencode

from clappy.core.http import PreparedRequest


def _full_url(request: PreparedRequest) -> str:
    if not request.params:
        return request.url
    separator = "&" if "?" in request.url else "?"
    return request.url + separator + urlencode(request.params)


def to_curl(request: PreparedRequest) -> str:
    """A ``curl`` command equivalent to ``request``."""
    parts = ["curl", "-X", request.method]
    for name, value in request.headers.items():
        parts += ["-H", quote(f"{name}: {value}")]
    if request.cookies:
        cookie = "; ".join(f"{name}={value}" for name, value in request.cookies.items())
        parts += ["-H", quote(f"Cookie: {cookie}")]
    if request.content is not None:
        parts += ["--data", quote(request.body_text or "")]
    parts.append(quote(_full_url(request)))
    return " ".join(parts)


def to_httpx(request: PreparedRequest) -> str:
    """A Python ``httpx`` snippet equivalent to ``request``."""
    lines = ["import httpx", "", "response = httpx.request("]
    lines.append(f"    {request.method!r},")
    lines.append(f"    {request.url!r},")
    if request.params:
        lines.append(f"    params={request.params!r},")
    if request.headers:
        lines.append(f"    headers={request.headers!r},")
    if request.cookies:
        lines.append(f"    cookies={request.cookies!r},")
    if request.content is not None:
        lines.append(f"    content={request.content!r},")
    lines.append(")")
    lines.append("print(response.status_code)")
    lines.append("print(response.text)")
    return "\n".join(lines)
