"""Lazy ``$ref`` resolution with a cycle guard.

OpenAPI schemas are routinely recursive (a tree node whose ``items`` reference the node
itself, a ``Category`` that lists sub-``Category`` objects, ...). Eagerly inlining every
``$ref`` at load time therefore infinite-loops. Instead we keep the raw document and
resolve references *on demand* — when a form or an example is built — cutting cycles so a
recursive schema renders as an expandable placeholder rather than hanging.

Only local pointers (``#/...``) are resolved here; external file/URL references are future
work (that is where the ``referencing`` dependency will earn its place).
"""

from __future__ import annotations

from typing import Any

from clappy.core.spec.errors import RefResolutionError

JsonSchema = dict[str, Any]

# Marker keys added to the output of :meth:`SchemaResolver.expand`.
CYCLE_MARKER = "x-clappy-cyclic"
TRUNCATED_MARKER = "x-clappy-truncated"


def _unescape_token(token: str) -> str:
    # RFC 6901: ``~1`` -> ``/`` and ``~0`` -> ``~`` (in that order).
    return token.replace("~1", "/").replace("~0", "~")


class SchemaResolver:
    """Resolves ``$ref`` pointers against a single in-memory spec document.

    ``max_depth`` bounds how many ``$ref`` hops :meth:`expand` will follow before it
    truncates — a safety net; ordinary cycles are cut earlier by path tracking.
    """

    def __init__(self, root: JsonSchema, *, max_depth: int = 64) -> None:
        self._root = root
        self.max_depth = max_depth

    def resolve_ref(self, ref: str) -> Any:
        """Resolve a single local JSON-pointer ``$ref`` to its target node (one hop).

        The returned node may itself contain further ``$ref``s — use :meth:`expand` to
        inline recursively.
        """
        if not ref.startswith("#"):
            raise RefResolutionError(
                f"External references are not supported yet: {ref!r}"
            )
        pointer = ref[1:]
        if pointer in ("", "/"):
            return self._root
        current: Any = self._root
        for raw_token in pointer.lstrip("/").split("/"):
            token = _unescape_token(raw_token)
            try:
                if isinstance(current, list):
                    current = current[int(token)]
                elif isinstance(current, dict):
                    current = current[token]
                else:
                    raise RefResolutionError(f"Cannot descend into {token!r} for {ref!r}")
            except (KeyError, IndexError, ValueError) as exc:
                raise RefResolutionError(f"Unresolved reference {ref!r}") from exc
        return current

    def expand(
        self,
        schema: Any,
        *,
        max_depth: int | None = None,
        _path: tuple[str, ...] = (),
        _depth: int = 0,
    ) -> Any:
        """Return a deep copy of ``schema`` with ``$ref``s inlined, cutting cycles.

        A ``$ref`` already on the current resolution path is replaced with a small
        placeholder carrying ``x-clappy-cyclic`` instead of being followed again, so
        recursive schemas terminate. Reaching ``max_depth`` yields ``x-clappy-truncated``.
        """
        limit = self.max_depth if max_depth is None else max_depth

        if isinstance(schema, dict):
            ref = schema.get("$ref")
            if isinstance(ref, str):
                if ref in _path:
                    return {"$ref": ref, CYCLE_MARKER: True}
                if _depth >= limit:
                    return {"$ref": ref, TRUNCATED_MARKER: True}
                target = self.resolve_ref(ref)
                expanded = self.expand(
                    target, max_depth=limit, _path=(*_path, ref), _depth=_depth + 1
                )
                # OpenAPI 3.1 allows sibling keywords next to ``$ref``; keep them.
                siblings = {k: v for k, v in schema.items() if k != "$ref"}
                if siblings and isinstance(expanded, dict):
                    merged = dict(expanded)
                    for key, value in siblings.items():
                        merged[key] = self.expand(
                            value, max_depth=limit, _path=_path, _depth=_depth
                        )
                    return merged
                return expanded
            return {
                key: self.expand(value, max_depth=limit, _path=_path, _depth=_depth)
                for key, value in schema.items()
            }
        if isinstance(schema, list):
            return [
                self.expand(item, max_depth=limit, _path=_path, _depth=_depth)
                for item in schema
            ]
        return schema
