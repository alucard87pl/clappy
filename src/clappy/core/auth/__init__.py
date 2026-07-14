"""Authentication: credential models, request signing, and secret storage."""

from clappy.core.auth.apply import apply, credential_from_value
from clappy.core.auth.schemes import (
    ApiKeyCredential,
    AuthError,
    BasicCredential,
    BearerCredential,
    Credential,
)
from clappy.core.auth.store import (
    delete_credential,
    load_credential,
    save_credential,
)

__all__ = [
    "ApiKeyCredential",
    "AuthError",
    "BasicCredential",
    "BearerCredential",
    "Credential",
    "apply",
    "credential_from_value",
    "delete_credential",
    "load_credential",
    "save_credential",
]
