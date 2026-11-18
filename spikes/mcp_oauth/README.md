# Spike: remote MCP connector with in-process OAuth

Phase 1, task 4. Disposable. It checks one thing: whether the official Python MCP SDK can
serve a remote connector to the Claude apps, with the OAuth authorization server running in
the same process, for a single user. Findings go to `docs/01-research.md`, task 4.

## What it contains

- `server.py`: an `MCPServer` (SDK `mcp==2.3.0`) with one read-only tool, `whoami`, and a
  `SingleUserProvider` that implements the SDK's authorization server protocol: dynamic
  client registration restricted to Claude's redirect URIs, a one-password login page, PKCE,
  and refresh-token rotation. Clients and tokens persist in a named volume.
- `compose.yaml`: the server plus an ngrok tunnel, both pinned by digest.

Access tokens live 300 s by default (`ACCESS_TOKEN_TTL`), so a refresh happens within one
sitting.

## Run

`.env` (git-ignored) holds `NGROK_AUTHTOKEN`, `SPIKE_PASSWORD` and `PUBLIC_URL`, the HTTPS
URL the tunnel serves. `PUBLIC_URL` must match the tunnel exactly: it becomes the OAuth
issuer and the protected resource identifier, and the client rejects any mismatch.

```sh
docker compose up -d --build
```

Then add a custom connector in the Claude app with the URL `$PUBLIC_URL/mcp`.

## Evidence

```sh
docker compose exec app cat /data/events.jsonl   # OAuth and tool events, no token values
open http://127.0.0.1:4040                       # ngrok inspector: raw requests from Claude
```

## Tear down

```sh
docker compose down -v
```

Then remove the connector in the Claude app.
