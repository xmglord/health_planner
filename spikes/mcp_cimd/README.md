# Spike: CIMD client registration on the SDK's authorization server

Phase 2, task 4a. Disposable. It checks whether the in-process authorization server of the
official Python SDK (`mcp==2.3.0`) can accept clients only through OAuth Client ID Metadata
Documents (CIMD), limited to an allowlist, with Dynamic Client Registration (DCR) off
(ADR 0005, item 2). Findings go to `docs/01-research.md`, task 4a.

Done when Claude web and Claude Code both connect through CIMD with DCR disabled, an unlisted
client ID is rejected, and the client document URLs of both surfaces are recorded.

## What it contains

- `server.py`: the task 4 server (`spikes/mcp_oauth`) with its client store replaced by
  CIMD. `get_client` fetches a client's metadata document only if the client ID is on
  `CIMD_ALLOWLIST`. The SDK's authorization server metadata is swapped for one that
  advertises `client_id_metadata_document_supported` and the `none` auth method, with no
  `registration_endpoint`. Loopback redirects match on any port, authorization responses
  carry `iss`, and tokens are bound to the connector URL. The login is still one password.
- `test_flow.py`: a scripted client that serves its own metadata documents on loopback and
  checks metadata, rejections, the full authorization flow, refresh rotation and audience
  binding.
- `compose.yaml`: the server plus an ngrok tunnel, both pinned by digest.
  `compose.test.yaml` overrides it for the local test.

## Local test

```sh
docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait app
docker compose -f compose.yaml -f compose.test.yaml exec app python test_flow.py
docker compose -f compose.yaml -f compose.test.yaml down -v
```

## Public run

`.env` (git-ignored) holds `NGROK_AUTHTOKEN`, `PUBLIC_URL` (the tunnel's HTTPS URL, exactly),
`SPIKE_PASSWORD` and `CIMD_ALLOWLIST` (comma-separated client metadata URLs).

1. **Observe.** Start with `CIMD_ALLOWLIST` empty, so every client is refused and logged:

   ```sh
   docker compose up -d --build
   ```

   Add a custom connector with the URL `$PUBLIC_URL/mcp` in Claude web, and the same server in
   Claude Code with `claude mcp add --transport http hp-cimd "$PUBLIC_URL/mcp"` and `/mcp`.
   Both must fail. Their client IDs appear as `client_rejected` events.
2. **Allow.** Put both client IDs in `CIMD_ALLOWLIST`, recreate the app with
   `docker compose up -d`, connect again from both surfaces and call `whoami`.

## Evidence

```sh
docker compose exec app cat /data/events.jsonl   # OAuth and tool events, no token values
open http://127.0.0.1:4040                       # ngrok inspector: raw requests from Claude
```

## Tear down

```sh
docker compose down -v
```

Then remove the connector in Claude and run `claude mcp remove hp-cimd`.
