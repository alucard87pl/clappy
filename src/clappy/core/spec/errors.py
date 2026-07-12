"""Exceptions raised while loading and normalizing specs."""

from __future__ import annotations


class SpecError(Exception):
    """Base error for anything wrong with loading/parsing/normalizing a spec."""


class SpecFetchError(SpecError):
    """The spec could not be read from its source (URL or file)."""


class SpecValidationError(SpecError):
    """The document is not a valid OpenAPI spec."""


class UnsupportedSpecError(SpecError):
    """The document is a spec version clappy cannot yet normalize."""


class RefResolutionError(SpecError):
    """A ``$ref`` could not be resolved."""
