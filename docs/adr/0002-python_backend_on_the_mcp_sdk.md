# ADR 0002 — Python backend on the official MCP SDK

**Status:** accepted, 2026-11-18

## Context

Phase 2 starts with the backend language, because the database, hosting and authorization
decisions depend on it. The most security-sensitive part of increment 1 is the OAuth authorization
server that Claude's connector requires (`docs/01-research.md`, task 4). The Phase 1 spike built it
in process with the Python SDK and observed the client behaviours a production server must handle:
confidential and public clients, the resource indicator, refresh before expiry and on a 401,
re-registration on reconnect.

The three official SDKs that could host the server, as published on 2026-11-18:

| | Python `mcp` 2.3.0 | TypeScript `@modelcontextprotocol/server` 2.4.0 | Kotlin `kotlin-sdk` (Ktor) |
|---|---|---|---|
| Authorization server | Included; exercised end to end by the spike | Only resource-server helpers in 2.x (`requireBearerAuth`, metadata router); the authorization server is the application's job | Not mentioned in the SDK documentation |
| Streamable HTTP, stateless | Yes (spike) | Yes | Yes (`mcpStatelessStreamableHttp`) |
| Fits the 512 MB machine of task 5 | Yes | Yes | Not measured; the JVM usually needs more memory |

The Android client (increment 3) will be Kotlin. Rule 2 requires it to show logged data offline,
which may include totals.

## Decision

1. The backend is **Python** (3.13, as in the spike) on the **official `mcp` SDK, 2.x line**,
   using its `MCPServer` and its authorization-server components, served by the SDK's own Starlette
   application.
2. No additional web framework at the start. If the Android client needs a REST API, it is mounted
   on the same Starlette application; adding a framework is a later, separate decision.
3. Arithmetic rules that a client must also apply offline are defined once, as **shared test
   vectors** (inputs and expected outputs in JSON, versioned in this repository). Every
   implementation, Python now and Kotlin later, must pass them in CI.

## Consequences

- The riskiest component reuses code already proven against the real client, instead of being
  rewritten in a language whose SDK does not provide it.
- Two languages exist once Android starts. Rule 1 changes form: from "one implementation" to "one
  specification, tested in every implementation". The test vectors are part of the domain model,
  not an afterthought.
- SDK churn is a known risk: 2.x renamed core classes, and most examples online target 1.x. The
  dependency is pinned exactly and upgraded deliberately, with the spike's scripted OAuth client
  as the regression check.
- Python suits the numeric parts (target estimation, import) without extra libraries, and matches
  the portfolio goal of AI engineering roles.
- The SDK's authorization server ties the authorization model to the SDK's provider interface.
  Replacing it with an external identity provider later stays possible: that is decision 4 of
  Phase 2, and this ADR does not prejudge it.
- Development tooling (dependency manager, linting, type checking) is decided with the first
  increment, as the Phase 0 rigor decision requires, and runs in containers.
