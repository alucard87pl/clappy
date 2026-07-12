"""Tests for credential injection and the keyring-backed store."""

from __future__ import annotations

import base64

import pytest

from clappy.core.auth import (
    ApiKeyCredential,
    AuthError,
    BasicCredential,
    BearerCredential,
    apply,
    delete_credential,
    load_credential,
    save_credential,
    store,
)
from clappy.core.http import PreparedRequest
from clappy.core.spec.model import ApiKeyLocation, SecurityScheme, SecuritySchemeType


def req() -> PreparedRequest:
    return PreparedRequest("GET", "https://api.test/x")


def scheme(**kw) -> SecurityScheme:
    return SecurityScheme(name=kw.pop("name", "s"), **kw)


def test_apikey_in_header() -> None:
    s = scheme(type=SecuritySchemeType.API_KEY, location=ApiKeyLocation.HEADER,
               parameter_name="X-API-Key")
    r = req()
    apply(r, s, ApiKeyCredential("secret"))
    assert r.headers["X-API-Key"] == "secret"


def test_apikey_in_query() -> None:
    s = scheme(type=SecuritySchemeType.API_KEY, location=ApiKeyLocation.QUERY,
               parameter_name="api_key")
    r = req()
    apply(r, s, ApiKeyCredential("v"))
    assert ("api_key", "v") in r.params


def test_apikey_in_cookie() -> None:
    s = scheme(type=SecuritySchemeType.API_KEY, location=ApiKeyLocation.COOKIE,
               parameter_name="sid")
    r = req()
    apply(r, s, ApiKeyCredential("v"))
    assert r.cookies["sid"] == "v"


def test_http_bearer() -> None:
    r = req()
    apply(r, scheme(type=SecuritySchemeType.HTTP, scheme="bearer"), BearerCredential("T"))
    assert r.headers["Authorization"] == "Bearer T"


def test_http_basic() -> None:
    r = req()
    apply(r, scheme(type=SecuritySchemeType.HTTP, scheme="basic"), BasicCredential("user", "pass"))
    expected = "Basic " + base64.b64encode(b"user:pass").decode()
    assert r.headers["Authorization"] == expected


def test_oauth2_uses_bearer_token() -> None:
    r = req()
    apply(r, scheme(type=SecuritySchemeType.OAUTH2, flows={"implicit": {}}), BearerCredential("AT"))
    assert r.headers["Authorization"] == "Bearer AT"


def test_wrong_credential_type_raises() -> None:
    with pytest.raises(AuthError):
        apply(req(), scheme(type=SecuritySchemeType.HTTP, scheme="basic"), BearerCredential("x"))


def test_unsupported_http_scheme_raises() -> None:
    with pytest.raises(AuthError):
        apply(req(), scheme(type=SecuritySchemeType.HTTP, scheme="digest"), BearerCredential("x"))


@pytest.fixture
def memory_keyring(monkeypatch: pytest.MonkeyPatch) -> dict:
    """Patch the keyring backend with an in-process dict (no OS keychain in tests)."""
    mem: dict[tuple[str, str], str] = {}
    monkeypatch.setattr(store.keyring, "set_password",
                        lambda svc, user, pw: mem.__setitem__((svc, user), pw))
    monkeypatch.setattr(store.keyring, "get_password",
                        lambda svc, user: mem.get((svc, user)))
    monkeypatch.setattr(store.keyring, "delete_password",
                        lambda svc, user: mem.pop((svc, user), None))
    return mem


def test_store_roundtrips_each_credential_type(memory_keyring: dict) -> None:
    save_credential("petstore", "api_key", ApiKeyCredential("s3cr3t"))
    assert load_credential("petstore", "api_key") == ApiKeyCredential("s3cr3t")

    save_credential("petstore", "auth", BearerCredential("tok"), profile="prod")
    assert load_credential("petstore", "auth", profile="prod") == BearerCredential("tok")

    save_credential("petstore", "basic", BasicCredential("u", "p"))
    assert load_credential("petstore", "basic") == BasicCredential("u", "p")


def test_store_load_missing_returns_none(memory_keyring: dict) -> None:
    assert load_credential("petstore", "nope") is None


def test_store_delete(memory_keyring: dict) -> None:
    save_credential("petstore", "api_key", ApiKeyCredential("x"))
    delete_credential("petstore", "api_key")
    assert load_credential("petstore", "api_key") is None


def test_profiles_are_isolated(memory_keyring: dict) -> None:
    save_credential("petstore", "api_key", ApiKeyCredential("dev"), profile="dev")
    save_credential("petstore", "api_key", ApiKeyCredential("prod"), profile="prod")
    assert load_credential("petstore", "api_key", profile="dev") == ApiKeyCredential("dev")
    assert load_credential("petstore", "api_key", profile="prod") == ApiKeyCredential("prod")
