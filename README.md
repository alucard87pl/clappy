# clappy

A terminal client for any **OpenAPI 3.x** ("Swagger-compatible") API. Point it at a
spec — a URL or a local JSON/YAML file — and it becomes a navigable, form-driven client:
browse endpoints, fill in parameters and bodies, authenticate, fire live requests, and
read formatted responses. TUI-first, with a scriptable CLI underneath.

## Status

Early development. Built in milestones:

1. **Spec core** ✅ — project scaffold + version-agnostic `ApiModel`, spec loader with
   validation and lazy `$ref` resolution, OpenAPI 3.x normalizer.
2. **Requests + auth + CLI** ✅ — httpx client, request builder/exporter, apiKey/Bearer/Basic
   auth, and the `load`/`ls`/`show`/`call`/`export`/`auth` CLI.
3. **TUI** ✅ — Textual app: endpoint tree, operation form + body editor, response viewer,
   server selector, keychain-backed auth modal, and a command palette.
4. **Polish** — history browser, response save/export, and the Swagger 2.0 seam.

Run `clappy` to load a spec, browse operations, then open the **Request** tab to fill in
parameters / body and **send** (`Ctrl+S`) — the response shows in the **Response** tab.
Press `a` (or use the `Ctrl+P` command palette) to store credentials in your OS keychain;
they're reused automatically on send. The same flow is available from the CLI
(`clappy call`).

## Architecture

All logic lives in a UI-free `clappy.core`; the Textual TUI (`clappy.tui`) and the Typer
CLI (`clappy.cli`) are thin layers over it. A normalized, version-agnostic `ApiModel`
means OpenAPI 3.x today (and Swagger 2.0 later) map into the same shape, so nothing
downstream branches on spec version.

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
clappy call getPetById --param petId=10 --server https://petstore3.swagger.io/api/v3
clappy export addPet --body '{"name":"Rex"}' --as curl   # curl/httpx snippet, no send
clappy auth set api_key                    # store a credential in the OS keychain
```

`call` auto-attaches stored credentials that satisfy the operation's security (use
`--no-auth` to skip, `--profile` to switch credential sets). Secrets live in your system
keychain, never in the config file.
