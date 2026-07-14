# clappy

A terminal client for any **OpenAPI 3.x or Swagger 2.0** API. Point it at a spec — a URL or
a local JSON/YAML file — and it becomes a navigable, form-driven client: browse endpoints,
fill in parameters and bodies, authenticate, fire live requests, and read formatted
responses. TUI-first, with a scriptable CLI underneath.

## Status

The four planned milestones are complete:

1. **Spec core** ✅ — version-agnostic `ApiModel`, spec loader with validation and lazy
   `$ref` resolution, OpenAPI 3.x normalizer.
2. **Requests + auth + CLI** ✅ — httpx client, request builder/exporter, apiKey/Bearer/Basic
   auth, and the `load`/`ls`/`show`/`call`/`export`/`auth`/`history` CLI.
3. **TUI** ✅ — endpoint tree, operation form + body editor, response viewer, server
   selector, keychain-backed auth modal, command palette, and a history tab.
4. **Polish + compat** ✅ — request/response history, response save/export, and a **Swagger
   2.0 adapter** that maps 2.0 specs into the same model as 3.x.

Run `clappy` to load a spec, browse operations, then open the **Request** tab to fill in
parameters / body and **send** (`Ctrl+S`) — the response shows in the **Response** tab, and
past calls in the **History** tab. Press `a` (or the `Ctrl+P` command palette) to store
credentials in your OS keychain; they're reused automatically on send. The same flow is
available from the CLI (`clappy call`).

## Architecture

All logic lives in a UI-free `clappy.core`; the Textual TUI (`clappy.tui`) and the Typer
CLI (`clappy.cli`) are thin layers over it. A normalized, version-agnostic `ApiModel` means
OpenAPI 3.x and Swagger 2.0 map into the same shape (via separate adapters), so nothing
downstream — request builder, auth, TUI, CLI — branches on spec version.

## Develop

```sh
uv sync                       # install deps (incl. dev group)
uv run clappy version         # smoke-test the entry point
uv run pytest                 # unit tests (offline, incl. TUI snapshots)
uv run pytest -m live         # opt-in live tests against public APIs
uv run pytest --snapshot-update  # regenerate TUI snapshot baselines after UI changes
uv run ruff check .           # lint
```

## Usage

Available now — the TUI explorer:

```sh
clappy                         # launch empty (load field prefilled with the Petstore)
clappy ./api.yaml              # launch preloaded from a file
clappy https://…/openapi.json  # launch preloaded from a URL
```

Inside the explorer: `Enter` in the load field to load, `/` to filter endpoints (matches
path, name, tag, summary), arrow keys / `Enter` to browse. Select an operation, open the
**Request** tab to fill server / parameters / body / auth, and press `Ctrl+S` (or the Send
button) — the **Response** tab shows the status, headers, and body. `q` to quit.

Available now — the CLI. `load` caches a spec and makes it active; later commands act on it:

```sh
clappy load https://api.apis.guru/v2/specs/apis.guru/2.2.0/openapi.json --name apisguru
clappy ls --tag store --grep order        # list operations (filter by tag/substring)
clappy show getMetrics                     # params, body schema, responses, security
clappy call getMetrics                     # send it; pretty-print the response
clappy call getMetrics --save metrics.json # also write the body to a file
clappy export addPet --body '{"name":"Rex"}' --as curl   # curl/httpx snippet, no send
clappy auth set api_key                    # store a credential in the OS keychain
clappy history                             # recent calls for the active spec
clappy history 1                           # show one call's response in detail
```

`call` auto-attaches stored credentials that satisfy the operation's security (use
`--no-auth` to skip, `--profile` to switch credential sets). Secrets live in your system
keychain, never in the config file; history redacts auth headers/params before writing.
