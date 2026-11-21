# ADR 0005 — In-process authorization server with CIMD and Google sign-in

**Status:** accepted, 2026-11-18. Item 2 confirmed by the CIMD spike on 2026-11-19
(`docs/01-research.md`, spike 4a), so the item 3 fallback does not apply. Item 2 amended on
2026-11-20: the client documents are pinned, not fetched (see the amendment at the end).

## Context

Claude's connector requires OAuth for a personal account (`docs/01-research.md`, task 4). The task 4
spike ran the Python SDK's authorization server in process, with Dynamic Client Registration (DCR)
and a single-password login page. Since then, two facts were verified on 2026-11-18 against primary
sources:

- The MCP specification, revision **2026-07-28**, says authorization servers and clients
  **SHOULD** support OAuth Client ID Metadata Documents (CIMD), and that DCR "is deprecated and
  retained for backwards compatibility". It also asks authorization servers to return the `iss`
  parameter (RFC 9207) and requires resource servers to validate the token audience (RFC 8707).
- Claude uses CIMD when the authorization server metadata advertises both
  `"client_id_metadata_document_supported": true` and `"none"` in
  `token_endpoint_auth_methods_supported`; otherwise it falls back to DCR. Claude Code identifies
  itself with its own CIMD and a loopback redirect on any port.

With DCR, anyone who knows the URL can register a client, and every reconnect leaves an orphaned
registration (task 4). With CIMD, the client ID is a URL whose document the server fetches. The
server can therefore accept only an allowlist of client documents and stores no registrations.
The SDK (`mcp` 2.3.0) does not implement CIMD on the server side.

The spike's login was one password on a public page, which is the weakest link for health data.

## Decision

1. The authorization server stays **in process**, built on the SDK's authorization components
   (ADR 0002). No external identity provider issues the MCP tokens.
2. **Client registration is CIMD only**, implemented in this codebase. The server accepts a
   client ID only if it is on an **allowlist** of Claude's client metadata URLs (the hosted apps'
   and Claude Code's). It validates every `redirect_uri` against the fetched document and
   advertises the two values Claude checks. **DCR is disabled**: there is no
   `registration_endpoint`. *(Amended 2026-11-20: the documents are pinned in the repository
   instead of fetched.)*
3. Fallback if the CIMD spike shows that it cannot be built cleanly on the SDK: keep DCR, but
   accept only the two redirect forms Claude uses (`https://claude.ai/api/mcp/auth_callback` and
   a port-agnostic loopback), and delete registrations that hold no live tokens.
4. **The user signs in with Google** (OpenID Connect, authorization code with PKCE, scopes
   `openid email`). The server accepts exactly one account: the configured email, with
   `email_verified` true. No password is stored, and Google's own MFA protects the login.
5. Token rules, from the task 4 measurements and the specification:
   - Access tokens live **1 hour**, well above Claude Code's refresh margin of at least 5 minutes.
   - Refresh tokens rotate, and a reused one gets `invalid_grant`.
   - Tokens are bound to the connector URL as their resource, and the server rejects any token
     issued for another audience (`validate_token_resource=True`).
   - Authorization responses carry `iss`.
6. The consent page shows the redirect URI's host, as the specification requires, and warns
   when the redirect is a loopback address.

## Consequences

- No registration storage, no orphaned clients, and foreign MCP clients cannot even obtain a
  client ID. The attack surface shrinks to the Google login and the token endpoints.
- More code of our own in a security-sensitive area: CIMD fetching and validation, with timeouts
  and caching. Tests cover the allowlist, redirect matching (including Claude Code's arbitrary
  ports) and the failure paths observed in task 4. The task 4 scripted client becomes the
  regression suite.
- Google becomes a dependency **only at login time**. Existing tokens keep working if Google is
  down; only a new connection or a reconnect needs it. Setup needs a Google Cloud OAuth client
  (no cost). Whether the `openid email` scopes need Google's app verification is checked at setup.
- The allowlist ties the server to Claude's published client documents. A new Claude surface
  with its own document needs an allowlist update. Since the 2026-11-20 amendment, that update
  is a reviewed change to the pinned file and a deploy.
- All parts cost $0/month, which keeps the total of ADR 0004 at ~$4.70.
- Every OAuth endpoint must answer well within Claude's limits (10 s, 30 s for refresh). Since
  the 2026-11-20 amendment, no request leaves the server during authorization.

## Amendment, 2026-11-20: pinned client documents

**Context.** At the first connection from Claude web to the deployed server, `/authorize` failed
with `Client ID 'https://claude.ai/oauth/mcp-oauth-client-metadata' not found`. The server log
showed `metadata document returned HTTP 403`. Measured the same day:

| Where | Client | Result |
|---|---|---|
| Fly machine (`iad`) | `httpx2`, default User-Agent, a curl one and a browser-like one | 403, `cf-mitigated: challenge` |
| Workstation (residential IP) | curl | 200 |
| Workstation | Python `urllib`, its default User-Agent | 403, no challenge header |
| Workstation | Python `urllib`, any other User-Agent | 200 |

`claude.ai` sits behind Cloudflare, which challenges requests from the Fly machine whatever the
User-Agent. The control that would separate the IP from the client's TLS fingerprint (`httpx2`
from the workstation) was not run, so the exact cause is unconfirmed; the fix below does not
depend on it. Spike 4a passed because it ran on the workstation. The documents carry no
`Cache-Control`, so the server was fetching one on every authorization; caching would not help.

**Decision.** The server never fetches a client document. The allowlist is the set of documents
pinned in `src/health_planner/auth/claude_clients.json`, each validated at startup by the same
rules as before (https client ID, `client_id` equal to its URL, no secret, auth method `none`,
non-empty `redirect_uris`); an invalid file stops the server. `scripts/refresh_client_documents.sh`
rewrites the file from a workstation, and the change is reviewed and committed like code. The
`CIMD_ALLOWLIST` environment variable is gone: the allowlist lives with its documents.

**Alternatives rejected.** Fetch first and fall back to the pinned copy: more code for a path that
never works from Fly. An egress proxy with another IP: cost, another part to run, and it could be
challenged too. Turning DCR on: reverses item 2.

**Consequences.** If Anthropic changes a document (say, a new `redirect_uri`), sign-in fails with
a redirect error, logged as `redirect_rejected`, until the file is refreshed and deployed. A new
Claude surface shows up as `client_rejected`, as before. No outbound request remains on the
authorization path, which also removes the fetch's timeout, size limit and SSRF surface.
