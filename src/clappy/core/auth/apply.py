"""Inject a credential into a :class:`~clappy.core.http.PreparedRequest`.

Pure and keyring-free: ``apply`` takes an already-resolved credential object so it is
trivial to unit-test. Fetching the secret from the OS keychain is a separate concern
(:mod:`clappy.core.auth.store`).
"""

from __future__ import annotations

import base64

from clappy.core.auth.schemes import (
    ApiKeyCredential,
    AuthError,
    BasicCredential,
    BearerCredential,
    Credential,
)
from clappy.core.http import PreparedRequest
from clappy.core.spec.model import (
    ApiKeyLocation,
    SecurityScheme,
    SecuritySchemeType,
)


def apply(request: PreparedRequest, scheme: SecurityScheme, credential: Credential) -> None:
    """Mutate ``request`` in place, signing it for ``scheme`` with ``credential``."""
    if scheme.type is SecuritySchemeType.API_KEY:
        _apply_api_key(request, scheme, _require(credential, ApiKeyCredential, scheme))
    elif scheme.type is SecuritySchemeType.HTTP:
        _apply_http(request, scheme, credential)
    elif scheme.type in (SecuritySchemeType.OAUTH2, SecuritySchemeType.OPEN_ID_CONNECT):
        # v1 accepts a manually-supplied access token and sends it as a bearer.
        token = _require(credential, BearerCredential, scheme)
        request.headers["Authorization"] = f"Bearer {token.token}"
    else:
        raise AuthError(f"Unsupported security scheme type: {scheme.type.value}")


def _apply_api_key(
    request: PreparedRequest, scheme: SecurityScheme, credential: ApiKeyCredential
) -> None:
    name = scheme.parameter_name
    if not name:
        raise AuthError(f"apiKey scheme {scheme.name!r} has no parameter name.")
    location = scheme.location or ApiKeyLocation.HEADER
    if location is ApiKeyLocation.HEADER:
        request.headers[name] = credential.value
    elif location is ApiKeyLocation.QUERY:
        request.params.append((name, credential.value))
    elif location is ApiKeyLocation.COOKIE:
        request.cookies[name] = credential.value


def _apply_http(
    request: PreparedRequest, scheme: SecurityScheme, credential: Credential
) -> None:
    http_scheme = (scheme.scheme or "").lower()
    if http_scheme == "bearer":
        token = _require(credential, BearerCredential, scheme)
        request.headers["Authorization"] = f"Bearer {token.token}"
    elif http_scheme == "basic":
        basic = _require(credential, BasicCredential, scheme)
        raw = f"{basic.username}:{basic.password}".encode()
        request.headers["Authorization"] = "Basic " + base64.b64encode(raw).decode("ascii")
    else:
        raise AuthError(f"Unsupported HTTP auth scheme: {scheme.scheme!r}")


def _require(credential: Credential, expected: type, scheme: SecurityScheme):
    if not isinstance(credential, expected):
        raise AuthError(
            f"Scheme {scheme.name!r} needs a {expected.__name__}, "
            f"got {type(credential).__name__}."
        )
    return credential
