"""Credential value objects for the auth schemes clappy supports in v1.

These are the *secrets a user supplies*, distinct from a
:class:`~clappy.core.spec.model.SecurityScheme` (which describes what the API expects).
:mod:`clappy.core.auth.apply` pairs a scheme with one of these to sign a request.
"""

from __future__ import annotations

from dataclasses import dataclass


class AuthError(Exception):
    """A credential could not be applied (wrong type for the scheme, unsupported scheme…)."""


@dataclass(frozen=True, slots=True)
class ApiKeyCredential:
    """A value placed in a header, query parameter, or cookie per the scheme."""

    value: str


@dataclass(frozen=True, slots=True)
class BearerCredential:
    """A token sent as ``Authorization: Bearer <token>`` (also covers OAuth2/JWT tokens)."""

    token: str


@dataclass(frozen=True, slots=True)
class BasicCredential:
    """HTTP Basic username/password."""

    username: str
    password: str


Credential = ApiKeyCredential | BearerCredential | BasicCredential
