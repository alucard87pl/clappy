"""Load a spec from a URL, file, or in-memory dict into a :class:`LoadedSpec`.

Steps: read bytes → parse JSON-or-YAML → (optionally) validate → normalize into the
version-agnostic :class:`~clappy.core.spec.model.Api` → bundle with a lazy
:class:`~clappy.core.spec.refs.SchemaResolver` over the raw document.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import yaml

from clappy.core.spec.errors import (
    SpecError,
    SpecFetchError,
    SpecValidationError,
)
from clappy.core.spec.model import Api
from clappy.core.spec.normalize import normalize
from clappy.core.spec.refs import SchemaResolver

# Re-exported so callers can `from clappy.core.spec.loader import SpecError`.
__all__ = ["LoadedSpec", "SpecError", "load_spec"]

_DEFAULT_TIMEOUT = 30.0


@dataclass(frozen=True, slots=True)
class LoadedSpec:
    """A loaded spec: the normalized model, its resolver, and the raw document."""

    api: Api
    resolver: SchemaResolver
    raw: dict[str, Any]
    origin: str | None = None  # URL or file path the spec came from, if any


def load_spec(
    source: str | Path | Mapping[str, Any],
    *,
    validate: bool = True,
    timeout: float = _DEFAULT_TIMEOUT,
) -> LoadedSpec:
    """Load and normalize a spec.

    ``source`` may be an ``http(s)://`` URL, a filesystem path (``str`` or ``Path``), or an
    already-parsed mapping. Set ``validate=False`` to skip OpenAPI schema validation for
    lenient specs.
    """
    raw, origin = _read(source, timeout=timeout)
    if not isinstance(raw, dict):
        raise SpecValidationError("Top-level spec document must be a mapping/object.")

    if validate:
        _validate(raw)

    api = normalize(raw)
    resolver = SchemaResolver(raw)
    return LoadedSpec(api=api, resolver=resolver, raw=raw, origin=origin)


def _read(
    source: str | Path | Mapping[str, Any], *, timeout: float
) -> tuple[Any, str | None]:
    if isinstance(source, Mapping):
        return dict(source), None
    if isinstance(source, Path):
        return _parse(_read_file(source)), str(source)
    if isinstance(source, str):
        if source.startswith(("http://", "https://")):
            return _parse(_fetch(source, timeout=timeout)), source
        return _parse(_read_file(Path(source))), source
    raise SpecError(f"Unsupported spec source type: {type(source).__name__}")


def _read_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SpecFetchError(f"Could not read spec file {path}: {exc}") from exc


def _fetch(url: str, *, timeout: float) -> str:
    try:
        response = httpx.get(url, timeout=timeout, follow_redirects=True)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SpecFetchError(f"Could not fetch spec from {url}: {exc}") from exc
    return response.text


def _parse(text: str) -> Any:
    """Parse a spec document. JSON first (strict, fast), YAML as a fallback."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise SpecValidationError(f"Spec is neither valid JSON nor YAML: {exc}") from exc


def _validate(raw: dict[str, Any]) -> None:
    from openapi_spec_validator import validate as _validate_spec
    from openapi_spec_validator.validation.exceptions import OpenAPIValidationError

    try:
        _validate_spec(raw)
    except OpenAPIValidationError as exc:
        raise SpecValidationError(f"Spec failed validation: {exc.message}") from exc
    except Exception as exc:  # noqa: BLE001 - surface any validator failure uniformly
        raise SpecValidationError(f"Spec failed validation: {exc}") from exc
