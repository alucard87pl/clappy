"""Persist credentials as secrets in the OS keychain via ``keyring``.

Only the secret material lives here; which scheme/profile a secret belongs to is recorded
(non-secret) in the config. Credentials are serialized to a small JSON blob so a single
keyring entry round-trips any of the supported credential types.
"""

from __future__ import annotations

import contextlib
import json

import keyring
from keyring.errors import KeyringError

from clappy.core.auth.schemes import (
    ApiKeyCredential,
    AuthError,
    BasicCredential,
    BearerCredential,
    Credential,
)

SERVICE = "clappy"


def _entry(api: str, scheme_name: str, profile: str) -> str:
    return f"{api}:{profile}:{scheme_name}"


def _serialize(credential: Credential) -> str:
    if isinstance(credential, ApiKeyCredential):
        return json.dumps({"type": "apiKey", "value": credential.value})
    if isinstance(credential, BearerCredential):
        return json.dumps({"type": "bearer", "token": credential.token})
    if isinstance(credential, BasicCredential):
        return json.dumps(
            {"type": "basic", "username": credential.username, "password": credential.password}
        )
    raise AuthError(f"Cannot store credential of type {type(credential).__name__}.")


def _deserialize(blob: str) -> Credential:
    data = json.loads(blob)
    kind = data.get("type")
    if kind == "apiKey":
        return ApiKeyCredential(value=data["value"])
    if kind == "bearer":
        return BearerCredential(token=data["token"])
    if kind == "basic":
        return BasicCredential(username=data["username"], password=data["password"])
    raise AuthError(f"Unknown stored credential type: {kind!r}")


def save_credential(
    api: str, scheme_name: str, credential: Credential, *, profile: str = "default"
) -> None:
    try:
        keyring.set_password(SERVICE, _entry(api, scheme_name, profile), _serialize(credential))
    except KeyringError as exc:
        raise AuthError(f"Could not store credential in the system keychain: {exc}") from exc


def load_credential(
    api: str, scheme_name: str, *, profile: str = "default"
) -> Credential | None:
    try:
        blob = keyring.get_password(SERVICE, _entry(api, scheme_name, profile))
    except KeyringError as exc:
        raise AuthError(f"Could not read credential from the system keychain: {exc}") from exc
    return _deserialize(blob) if blob else None


def delete_credential(api: str, scheme_name: str, *, profile: str = "default") -> None:
    # Deleting a non-existent secret is not an error worth surfacing.
    with contextlib.suppress(KeyringError):
        keyring.delete_password(SERVICE, _entry(api, scheme_name, profile))
