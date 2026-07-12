# clappy

A terminal client for any **OpenAPI 3.x** ("Swagger-compatible") API. Point it at a
spec — a URL or a local JSON/YAML file — and it becomes a navigable, form-driven client:
browse endpoints, fill in parameters and bodies, authenticate, fire live requests, and
read formatted responses. TUI-first, with a scriptable CLI underneath.

## Status

Early development. Built in milestones:

1. **Spec core** — project scaffold + version-agnostic `ApiModel`, spec loader with
   validation and lazy `$ref` resolution, OpenAPI 3.x normalizer. ← _in progress_
2. **Requests + auth + CLI** — httpx client, request builder/validator/exporter,
   apiKey/Bearer/Basic auth, and the `load`/`ls`/`show`/`call`/`auth`/`export` CLI.
3. **TUI** — Textual app: endpoint tree, operation form, auth modal, response viewer.
4. **Polish** — command palette, history browser, export, and the Swagger 2.0 seam.

## Architecture

All logic lives in a UI-free `clappy.core`; the Textual TUI (`clappy.tui`) and the Typer
CLI (`clappy.cli`) are thin layers over it. A normalized, version-agnostic `ApiModel`
means OpenAPI 3.x today (and Swagger 2.0 later) map into the same shape, so nothing
downstream branches on spec version.

## Develop

```sh
uv sync                       # install deps (incl. dev group)
uv run clappy version         # smoke-test the entry point
uv run pytest                 # unit tests (offline)
uv run pytest -m live         # opt-in live tests against public APIs
uv run ruff check .           # lint
```

## Usage (target)

```sh
clappy                                   # launch the TUI
clappy load https://petstore3.swagger.io/api/v3/openapi.json
clappy ls --tag pet
clappy call findPetsByStatus --param status=available
```
