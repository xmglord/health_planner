# Phase 1 — Research

Working document. Records what was measured, how, and what it implies. Findings here feed the
Phase 2 architecture decisions and the ADRs; nothing here is a closed decision until it is written
into an ADR.

**Last updated:** 2026-12-11 (tasks 7 and 9). Task numbering follows the re-scoped breakdown in
`docs/00-phase-plan.md`.

| Task | Status |
|---|---|
| 1 — Local inference on the 6 GB ceiling | ✅ measured; off the critical path since ADR 0001 |
| 2 — Food databases | 🔶 partial; demoted to fallback |
| 3 — Current workflow review | ✅ 2026-11-17 |
| 4 — Remote MCP requirements | ✅ spike passed 2026-11-17 |
| 5 — Hosting | ✅ researched 2026-11-18; decision in Phase 2 |
| 6 — Import mapping | ✅ 2026-11-18 |
| 8 — Targets | ✅ researched 2026-11-18 |
| 7 — Training progression | ✅ researched 2026-12-11; rules adopted in ADR 0007 |
| 9 — Android client and watch data | ✅ researched 2026-12-11 |

---

## Task 1 — Local inference on the 6 GB VRAM ceiling

### Setup

Ollama 0.32.9, pinned by digest, running in Docker with the NVIDIA container runtime
(`nvidia-container-toolkit` 1.20.0, driver 580.173.02, CUDA 13) on an RTX 3060 Laptop GPU with 6 GB
of VRAM. Scripts and raw results live in `spikes/ollama/`. Everything below is reproducible with
`./bench.sh` and `./sustained.sh`.

Ollama reports the GPU as **5.7 GiB total, 5.5 GiB available**, and in practice never allocated more
than **~4.6 GiB** to a model before spilling the remainder to CPU. The working budget is therefore
4.6 GiB, not the nominal 6 GB.

The probe prompt is a Spanish meal-extraction prompt (`prompt_extraction.txt`) shaped like the real
workload, with `format: json` and `think: false`. Sampling is deterministic (`temperature 0`,
`seed 42`); this measures capacity and speed, not answer quality.

### Method notes — three corrections that changed the numbers

These are recorded because each one produced a wrong result first, and any future re-run will hit
them again.

1. **Reasoning models must be told to stop reasoning.** `qwen3` defaults to emitting a thinking
   block and spent its entire 120-token budget on it, returning an empty response. Mapping free text
   to database entries needs no chain of thought. Without `think: false` the benchmark compares
   reasoning verbosity, not extraction throughput. All four candidates accept the field.
2. **One warm-up call is not enough.** The first measured call after loading a model reported
   prompt-eval speeds up to 200x too low — 30 tok/s on a cell whose steady state is ~6000 tok/s.
   Repeating the cell gave 709, then 6637, then 5819. Each cell now discards two calls and reports
   the median of three.
3. **The GPU throttles hard, and it contaminates everything.** Under load the die reaches 88 °C and
   the driver activates *SW Thermal Slowdown*, dropping the SM clock from 2100 MHz to 210 MHz. An
   uncooled benchmark measures the heatsink, and because the heat carries over between cells, row
   order decides the winner. Each cell now waits for the die to fall below 62 °C first, and records
   die temperature and clock so any residual effect stays visible in the CSV.

The first, uncooled run is kept as `results_run1_no_cooldown.csv` for comparison.

### Results — capacity (thermally independent)

| Model | num_ctx | GPU resident | Model size | VRAM |
|---|---|---|---|---|
| qwen3:4b | 4096 | 100 % | 3031 MiB | 3031 MiB |
| qwen3:4b | 8192 | 100 % | 3694 MiB | 3694 MiB |
| qwen3:4b | 16384 | **88.7 %** | 5154 MiB | 4574 MiB |
| qwen3:4b | 32768 | **63.8 %** | 7288 MiB | 4648 MiB |
| gemma3:4b | 4096 | 100 % | 2742 MiB | 2742 MiB |
| gemma3:4b | 8192 | 100 % | 2746 MiB | 2746 MiB |
| gemma3:4b | 16384 | 100 % | 2754 MiB | 2754 MiB |
| gemma3:4b | 32768 | **100 %** | 2770 MiB | 2770 MiB |

**The 8B class does not fit.** From the uncooled run, which is valid for capacity because VRAM
allocation does not depend on temperature: `qwen3:8b` spills at **every** context length tested,
including 4096 (79.7 % resident), and `llama3.1:8b` likewise (86.0 % resident at 4096). Their VRAM
plateaus at ~4.5–4.6 GiB regardless of context, confirming that ceiling. Partial CPU offload is the
one failure mode this project cannot absorb, so 8B is out on this hardware.

**gemma3:4b's KV cache barely grows**: 2742 → 2770 MiB from 4k to 32k context, a 28 MiB increase for
8x the context. `qwen3:4b` grows 3031 → 7288 MiB over the same range and spills at 16k. This is
architectural — Gemma 3 interleaves sliding-window and global attention layers, so most layers cache
a fixed window instead of the full context. On a 4.6 GiB budget that difference decides the model.

### Results — throughput

Burst, from a cooled GPU, median of three (generation tokens/s):

| Model | 4096 | 8192 | 16384 | 32768 |
|---|---|---|---|---|
| qwen3:4b | 79 | 73 | 62 (spilled) | 30 (spilled) |
| gemma3:4b | 59 | 57 | 59 | 55 |

`qwen3:4b` is faster where both fit, and much faster at prompt eval (~9000 vs ~2800 tok/s), which
matters if the prompt carries a long list of food-database candidates.

Sustained, 5 minutes of continuous generation at 8192 context:

| | gemma3:4b | qwen3:4b |
|---|---|---|
| First 30 s | 69 tok/s | 50 tok/s |
| Last 60 s | **16 tok/s** | **16 tok/s** |
| Drop | 79 % | 79 % |

The decay curve for `gemma3:4b`:

```
t=  3s  75 tok/s  79°C  1417 MHz  80.0 W
t= 19s  68 tok/s  87°C  1125 MHz  70.8 W
t= 40s  49 tok/s  88°C   900 MHz  63.0 W
t= 68s  34 tok/s  88°C   427 MHz  54.7 W
t=108s  23 tok/s  88°C   307 MHz  51.2 W
t=216s  17 tok/s  88°C   217 MHz  47.1 W
t=300s  16 tok/s  88°C   210 MHz  46.2 W
```

Both models converge on the same 16 tok/s floor because the floor is thermal, not architectural.
Package power falls from 80 W to 46 W. **Under sustained load, model choice stops mattering; the
heatsink sets the speed.**

### What this means

**For the real workload, local inference is viable.** A meal extraction is roughly 200 output tokens.
At burst speed that is about 3 seconds. A single user logging 5–10 meals a day leaves minutes of idle
between requests, so the GPU stays in the burst regime and never approaches the thermal floor. The
sustained test models a continuously loaded service, which this application is not.

**For batch evaluation, it is not.** Task 8 runs 30–50 meals through several models back to back —
exactly the sustained regime. Planning those runs at burst speed would underestimate them by 4x, and
comparing a model measured early in a batch against one measured late would produce a ranking that
reflects heat, not quality. Evaluation runs need cooldown gates, and their wall-clock cost should be
budgeted at ~16 tok/s.

**For hosting, this is evidence the Phase 0 cost analysis did not have.** Keeping the development
host always on as the backend is not merely a power-bill and availability question: this class of
hardware cannot hold inference throughput under load. It reinforces the decision to keep `InferenceProvider` swappable rather than
committing to local inference in production.

**Model recommendation, pending quality data:** `gemma3:4b` for its flat VRAM curve — it is the only
candidate that stays fully resident at 32k context, and long context is exactly what a prompt
carrying database candidates will need. `qwen3:4b` is the faster model where it fits and should stay
in the comparison until task 8 measures extraction quality, which is the criterion that actually
decides. Neither is chosen yet: speed and fit are necessary, not sufficient.

---

## Task 2 — Food databases

> **2026-11-17:** demoted to fallback. The user's own catalog, built from nutrition labels, covers
> most of what is eaten at home (task 3). The findings below remain the reference for foods outside
> that catalog.

Mexican coverage is the deciding criterion. This is the system's source of truth, and under the
project's first non-negotiable rule the LLM only maps text to entries in it.

### CONABIO / INCMNSZ — "Tabla de composición de alimentos extendida 2019"

Compiled by the Instituto Nacional de Ciencias Médicas y Nutrición Salvador Zubirán, published
through CONABIO's SiAgro system. **3,930 food records** in 17 groups — including a group for insects,
which no US database will carry — with **45,619 quantitative characteristics** (~11.6 per record).
Values are per 100 g of edible portion, and the edible-portion factor is included.

Access is better than expected: a **public GraphQL endpoint with introspection enabled** at
`https://nutricion-siagro.conabio.gob.mx/graphql`. No key, no scraping. Records carry
`conabio_id`, the original INCMNSZ key, food description **in Spanish and English**, taxonomic
linkage, and often a `procedencia` (place of origin).

Nutrient coverage across the 3,930 records, counted directly:

| Characteristic | Count |
|---|---|
| Energía (kJ and kcal, ~2 rows per food) | 5,684 |
| Proteína | 3,305 |
| Humedad | 3,234 |
| Extracto etéreo (fat) | 3,047 |
| Cenizas | 3,043 |
| Hidratos de carbono | 2,785 |
| Calcio / Hierro / Sodio | 1,453 / 1,428 / 1,176 |

So roughly 71–78 % of records carry a full proximate analysis; the rest are partial records from
targeted studies. Note the naming: fat is `Extracto etéreo`, not `lípidos` or `grasa` — searching for
the obvious Spanish terms returns zero.

**The blocking problem is not coverage, it is duplication.** "Maiz Tortilla" is not one food in this
database; it is more than twenty analyses of different samples, and they disagree:

| conabio_id | procedencia | kcal/100 g | protein | characteristics |
|---|---|---|---|---|
| 2262 | — | 224 | 5.8 g | 37 |
| 2263 | Yucatán | **289** | 5.5 g | 16 |
| 2264 | Distrito Federal | 218 | 6.0 g | 16 |
| 2268 | Benito Juárez, DF | 207 | 5.2 g | 10 |
| 2269 | Coyoacán, DF | **194** | 4.5 g | 10 |
| 2265 | — | — | — | 2 |
| 2266 | Rural | — | — | 12 |

That is a **49 % spread in energy** for the same food name, plus sibling records under different
descriptions (`Maiz Amarillo, Tortilla`, `Maiz Blanco, Tortilla`, `Maiz Azul, Tortilla`) that carry
only fiber and minerals.

This has a direct consequence for the project's first rule. "The LLM never produces numbers, it only
maps text to database entries" sounds deterministic, but mapping *"2 tortillas"* means choosing among
twenty rows that differ by half. The arithmetic downstream is reproducible; the row choice, which
dominates the result, is not. Auditability requires that the chosen row be recorded with the entry,
and the schema needs a curation layer — a canonical entry per food, aggregated or explicitly chosen,
with the raw sample rows retained for provenance. **This is a Phase 2 architecture decision, and it
is the real complexity of the mapping layer.**

Still to determine: licence and terms of use. The technical documentation PDF does not state them,
and the portal is a JavaScript application whose terms page has not been read yet. **This is a
blocker for using it in a product** and must be resolved before the database is chosen.

### USDA FoodData Central

Partially measured; the shared `DEMO_KEY` exhausted its 30 requests/hour quota mid-measurement.
What was measured, restricted to the generic datasets (Foundation, SR Legacy, Survey/FNDDS) rather
than the US-retail Branded set:

- `tortilla` → 101 generic entries, top hit `Tortilla, corn [Survey (FNDDS)]`
- `pozole` → 1 entry, `Soup, pozole [Survey (FNDDS)]`
- `chilaquiles` → 1 entry `[Survey (FNDDS)]`
- `tortilla`, unrestricted → 5,627 hits, overwhelmingly US branded products

FNDDS carries Mexican-American dishes because it backs NHANES dietary surveys, so coverage of
Mexican food is real but thin and US-centric in preparation. Bulk downloads are public and need no
key; the remaining measurement should use the dump rather than the API.

### Open Food Facts

**Not measured.** The service returned HTTP 502 across every endpoint tried on 2026-08-12 — the v2
search API, the country facet JSON, and the site itself. Coverage figures for Mexico remain unknown;
no estimate is recorded here in place of a measurement. Not disqualifying: production use would
ingest the bulk dump rather than call the API at runtime.

### Reading so far

The candidates are not substitutes, and the likely answer is a layered source of truth rather than a
single database: CONABIO for generic Mexican foods, Open Food Facts for barcoded retail products,
USDA where a generic entry is missing. That layering multiplies the duplication problem above rather
than solving it, which strengthens the case that curation, not lookup, is the hard part.

---

## Task 3 — Current workflow

Reviewed on 2026-11-17 from the chat history of the two agents and the two spreadsheets they
maintain. Raw data stays outside the repository; only aggregate observations are recorded here.

### Shape of the workflow

- **Diet:** the agent plans meals from an inventory; the user reports weights per product, several
  messages per active day, and the agent computes totals, decrements inventory and writes rows.
  Food eaten out is reported with photos of the dish, the menu or the label. A per-chat image limit already forced one chat migration, carried over with a
  hand-written handoff prompt.
- **Training:** the agent prescribes a numbered session; the user replies "1. done … 12. done" with
  deviations noted inline, then types the watch summary by hand (duration, work time, heart rate,
  calories). Running is reported as watch figures as well.
- **Coordination:** the two agents share a spreadsheet but exchange context through prompts the user
  copies from one chat to the other (checkpoints, changes to the weekly structure).

### What the data shows

- **The bookkeeping is done by the LLM, and it is the main source of error.** The diet chat issued
  more than 550 spreadsheet writes in 66 days. Defects found in the sheets: durations in mm:ss
  stored as h:mm:ss, "not available" text in numeric columns, a real zero that the schema cannot
  tell apart from a missing value, notes shifted to the wrong rows, formulas that must be copied by
  hand to each new row. (Corrected 2026-11-18: the 0 kcal day was first read as a missing record;
  task 6 confirmed it is a real value, see defect D4.)
- **Training results are not structured.** "Done as prescribed" is never written down, because the
  prescription only exists in the chat. The strength log keeps highlights in free text (sets, reps
  and load in one string). Some sessions recorded by the watch have no exercise rows at all.
  Progression cannot be computed from this, so it is planned from memory.
- **There is progress the user does not see.** Periodic tests and the watch data show progress,
  but nothing plots it, so the perception is "no progress". Visualization is part of the problem, not
  decoration.
- **Rule 1 is violated today.** The agents do the arithmetic, "recalibrate" expenditure estimates,
  and once declared body recomposition from a bioimpedance scale whose daily readings scatter by
  more than a percentage point.
- **The user's product catalog is a de facto food database:** per-100 g values, an explicit source
  per product (label, generic, estimated) and measured yields for frozen products. It sidesteps
  most of the duplication problem found in task 2.

### Implications

Recorded as ADR 0001: a domain backend that owns plan, log and catalog, exposed over MCP to the
existing chat client first, with diet as the first increment.

---

## Task 4 — Remote MCP for the user's Claude client

Read from Anthropic's connector documentation on 2026-11-17 (sources at the end of this section).
Nothing here has been exercised yet; the spike below is what turns it into a measurement.

### What the client requires

- **Transport:** Streamable HTTP. The legacy HTTP+SSE transport still works but is being
  deprecated.
- **Reachability:** the server must be on the public internet over HTTPS. Requests come from
  Anthropic's infrastructure, not from the user's device, from `160.79.104.0/21`.
- **One connector, every surface:** the same connector infrastructure backs the web app, the
  desktop and mobile apps, and Claude Code. A personal account adds a server by URL as a *custom
  connector*, with no review by Anthropic.
- **Limits:** ~150,000 characters per tool result and 240 s per tool call on the hosted apps.
- **Supported features:** tools, prompts, resources, and text and image tool results. Not
  supported: resource subscriptions, sampling, draft capabilities. *MCP Apps*, interactive UI
  rendered inside the conversation, are supported. This is a candidate for in-chat charts.

### Authentication — the real cost

Three options exist, and only one fits a single user holding health data:

| Type | Fits? | Why |
|---|---|---|
| No authentication | **No** | Anyone who learns the URL can read and write the data. An IP allowlist does not help, because the allowed range is all of Anthropic's egress and is shared with every other user. |
| Static header credential | **No** | The documentation limits it to organizations, but the custom-connector dialog of a personal account offers up to four request headers (seen 2026-11-17). Still not a fit on its own: a header on a public URL is a shared secret with no rotation and no login. It is sent *alongside* the OAuth token, so it can add defence in depth, not replace OAuth. |
| OAuth 2.x | **Yes** | The only option that protects a personal account. |

So **the first increment needs an OAuth authorization server**, either self-hosted or from an
identity provider. Claude's client constraints, all of which a spike must cover:

- An unauthenticated request must get a **401** with
  `WWW-Authenticate: Bearer resource_metadata="…"` pointing to protected resource metadata
  (RFC 9728). Its `resource` field must equal the server URL exactly, and only the first entry of
  `authorization_servers` is used.
- Client registration through **Dynamic Client Registration** (`registration_endpoint`) or a
  **Client ID Metadata Document**, which needs `client_id_metadata_document_supported: true` and
  `none` in `token_endpoint_auth_methods_supported`.
- **PKCE S256** on every authorization request.
- Redirect URI `https://claude.ai/api/mcp/auth_callback`, plus loopback redirects on any port for
  Claude Code.
- The token endpoint accepts `application/x-www-form-urlencoded`, returns `invalid_grant` for dead
  refresh tokens and rotates refresh tokens for public clients.
- Discovery, registration and token endpoints must answer within 10 s, and refresh within 30 s.

### Implications

- **Authentication is the largest unknown of increment 1, not the domain logic.** Choosing between a
  self-hosted authorization server and an external identity provider is a Phase 2 decision. Its
  inputs are which libraries implement the server side of these constraints and what each identity
  provider costs at one user.
- **Photos never reach the backend as photos.** Tool arguments are structured data. The client
  reads the photo and calls a tool with its interpretation, which is exactly the "estimated, with
  source and confidence" path rule 1 requires.
- **Visualization has an in-chat path** through MCP Apps, in addition to the Android client.
- Development can use a tunnel to a local server. The documentation recommends Cloudflare Tunnel or
  ngrok, with authentication kept on while the tunnel is open.

### Spike — passed 2026-11-17

Code and run instructions: `spikes/mcp_oauth/`. A Python server on the official SDK (`mcp==2.3.0`)
with one read-only tool, and the OAuth authorization server **in the same process**: the SDK
provides the endpoints, the spike supplies storage, a one-password login page, and refresh-token
rotation (~300 lines in total). Exposed through an ngrok tunnel on the account's free dev domain.

Done criteria, all met: the connector shows as connected, the tool was called from the web app and
from the mobile app, and a refresh was observed (access token TTL lowered to 300 s for the test).
Before going public, a scripted client passed the full flow locally: 401 with
`resource_metadata`, DCR, PKCE S256, login, code exchange, expiry, refresh rotation, and
`invalid_grant` on a reused refresh token.

What the server log and the tunnel inspector showed:

- **Discovery before the dialog.** Pasting the URL triggers protected-resource metadata,
  authorization-server metadata and an unauthenticated `POST /mcp`. The dialog then preselects
  "Sign in now" and "Register automatically (DCR)". CIMD was not offered because the server does
  not advertise it.
- **Claude registers as a confidential client** (`client_secret_post`), not as a public one. The
  SDK's metadata only advertises `client_secret_post` and `client_secret_basic`, so this matches.
  The constraint about `none` applies only to CIMD, and the SDK does not implement CIMD on the
  server side.
- **Claude sends the RFC 8707 `resource` indicator**, equal to the server URL, on authorize and
  token requests. The server can therefore bind tokens to its resource
  (`validate_token_resource=True`); the spike left it off.
- **Refresh is proactive.** The access token expired at 05:40:11 UTC; at the next use, 05:43:16,
  Claude called `/token` with the refresh token before calling `/mcp`, with no 401 in between. It
  accepted the rotated refresh token.
- **One connection serves every surface.** The web and mobile calls arrived with the same client
  and the same token, from Anthropic's backend (`User-Agent: Claude-User`, no `Origin` header). The
  server cannot tell which app the user is in.
- **Each tool use costs several requests.** Around six `POST /mcp` per tool call. Fine at one user;
  relevant for logging, because a request is not a tool call.
- **SDK maturity: sufficient, with one trap.** `mcp` 2.x renamed `FastMCP` to `MCPServer` and
  changed APIs, so most examples online (written for 1.x) no longer run. The authorization-server
  protocol is small and its handlers already enforce PKCE, redirect-URI matching and the
  `invalid_grant` responses Claude expects.

- **Claude uses the stateless protocol revision.** Requests carry no `Mcp-Session-Id`; each tool
  use starts with `server/discover`, and the backend keeps a `subscriptions/listen` stream open,
  which reconnects within a second of a server restart.

Follow-up checks, run the same night:

| Check | What was done | Result |
|---|---|---|
| Server restart | Restarted the server container with the access token expired and the refresh token persisted on disk | Pass. Claude refreshed with the reloaded refresh token; no new login. |
| Claude Code as a client | Added the server explicitly with `claude mcp add --transport http`, authenticated through `/mcp` | Pass. Registers as a **public** client (`none`) with a loopback redirect on an arbitrary port, so the server must accept both client types. |
| Claude Code refresh cadence | With a 300 s TTL, Claude Code refreshed four times within a second of logging in and again with 4.5 min left. Raised the TTL to 3600 s and called the tool twice | Refreshes are margin-based, not per call: no refresh with 54 min left. The margin is at least 5 min and under 54 min. **Access token TTL must sit well above 5 min**, or Claude Code refreshes on every use. |
| Access token unknown to the server, refresh token valid (a restored older dump) | Deleted the web client's unexpired access token from the server state | Pass, transparent. The first request got a 401, Claude refreshed and retried without user action. Claude refreshes both before expiry and on a 401. |
| Refresh token rejected (revoked or expired) | Deleted the web client's access and refresh tokens | Pass, visible. One `/token` attempt returned `invalid_grant`; Claude did not retry it. The tool call shows as failed, the model explains it, and a "Reconnect" card appears. **Reconnecting registers a new DCR client** instead of reusing the old one, which stays orphaned. |

Implication of the last row: the production server needs a cleanup of clients that hold no live
tokens, or registrations accumulate with every reconnect. ADR 0005 removes the need: with CIMD
there are no registrations (spike 4a below).

### Spike 4a — CIMD client registration, passed 2026-11-19

Code and run instructions: `spikes/mcp_cimd/`. The task 4 server with its client store replaced
by Client ID Metadata Documents, DCR off and an allowlist of client IDs (ADR 0005, item 2). It runs
on the SDK (`mcp==2.3.0`) unpatched. It takes three extension points: a `get_client` that fetches
and validates the document, a client subclass for port-agnostic loopback redirects, and a
replacement for the SDK's authorization server metadata route, which is hard-coded without CIMD or
the `none` auth method. Before going public, a scripted client (`test_flow.py`, 28 checks) passed
locally. It covers the metadata, unlisted and malformed documents, redirect matching, PKCE, refresh
rotation, `invalid_grant` on reuse, and audience binding.

Done criteria, all met: Claude web and Claude Code both connected through CIMD with no
`registration_endpoint`, and `whoami` reported each surface's metadata URL as its client ID. With an
empty allowlist both were refused in 1–2 ms, without fetching their documents. The client IDs were
taken from those refusals, not assumed:

| Surface | Client ID | Document (fetched 2026-11-19) |
|---|---|---|
| Claude web (hosted apps) | `https://claude.ai/oauth/mcp-oauth-client-metadata` | redirect `https://claude.ai/api/mcp/auth_callback`; auth method `none`; grants `authorization_code`, `refresh_token` and `urn:ietf:params:oauth:grant-type:jwt-bearer` |
| Claude Code | `https://claude.ai/oauth/claude-code-client-metadata` | redirects `http://localhost/callback` and `http://127.0.0.1/callback`, used as `http://localhost:<port>/callback`; auth method `none` |

Both documents are served with `Cache-Control: public, max-age=300`.

What the run showed:

- **The dialog follows the metadata.** With `client_id_metadata_document_supported` and `none`
  advertised, the custom-connector dialog marks CIMD ("Use Claude's published identity") as
  detected and preselects it. The task 4 server, without them, got DCR preselected.
- **Both clients enforce RFC 9207 exactly.** The first allowed attempt failed on both surfaces after
  a successful login. The metadata `issuer` was `https://<host>/` because pydantic's `AnyHttpUrl`
  adds a trailing slash. The `iss` sent was `https://<host>`, the same as the protected resource
  metadata's `authorization_servers`. Claude web stopped with "couldn't confirm the identity of
  spike's sign-in service". Claude Code reported `Issuer mismatch in authorization response
  (RFC 9207)`. The task 4 spike never sent `iss`, so it never hit this. Fixed by publishing the
  issuer as the bare string; the scripted test now asserts that `issuer`, `iss` and
  `authorization_servers` are identical.
- **The fetch fits Claude's limits.** `/authorize` and `/token` took 104–410 ms when they fetched a
  document and 2–14 ms from the cache, against a 10 s limit.
- **Refresh survives a restart with an empty cache.** Access tokens were deleted and the server
  restarted. Claude Code refreshed one second after the restart, as it reconnected. Claude web
  refreshed at its next request. Both re-fetched their documents, and neither asked for a login.
- **The SDK checks the audience only at the resource server.** `/authorize` and `/token` accept any
  `resource` and issue a token for it. `validate_token_resource=True` then rejects that token at
  `/mcp`, as the scripted test shows. Production should also refuse a foreign `resource` at
  `/authorize`.
- **One unexplained `ERR_NGROK_3004`** (invalid upstream response) appeared in the browser during a
  Claude Code attempt around the time the app was rebuilt. Neither the app nor the ngrok inspector
  recorded a failed request, and the retry worked. It happened once, so no cause is claimed. If it
  recurs, check whether the request appears in the inspector at all.

For increment 1:

- Honour the documents' `Cache-Control` (300 s) instead of the spike's fixed hour. A document
  changed by Anthropic then takes effect within minutes.
- Claude's documents use the auth method `none`. The server therefore needs no client secrets and
  no `private_key_jwt`.
- The allowlist holds the two URLs above. A new surface shows up as a `client_rejected` event, and
  allowing it is a configuration change.

Sources: [Build an MCP server for Claude](https://claude.com/docs/connectors/building),
[Authentication for connectors](https://claude.com/docs/connectors/building/authentication),
[Test your connector](https://claude.com/docs/connectors/building/testing).

---

## Task 5 — Hosting

Researched 2026-11-18 from the providers' pricing pages. Prices change often (Fly raised RAM
prices on 2026-10-01; Hetzner raised prices twice in 2026), so re-check them at decision time.
Nothing here is deployed yet.

### Requirements, from the task 4 spike and rule 3

- **Always on.** Claude's backend keeps a `subscriptions/listen` stream open and reconnects within
  a second when it drops (measured in task 4). A platform that scales to zero either stays awake
  because of that stream or breaks it, so scale-to-zero buys nothing here. Proxy idle timeouts are
  tolerable for the same reason, but each candidate needs a smoke test.
- **HTTPS on a stable URL.** The connector URL is also the OAuth `resource` the tokens are bound
  to. Changing the URL means adding the connector again and logging in again. **To move hosts by
  "point DNS", the URL must be on a domain the user controls from day one**, not on the provider's
  subdomain.
- **A persistent volume, or a managed database, with backups**, and a restore that has been tested.
  A snapshot kept by the same provider does not count as the off-site copy: a nightly logical dump
  to separate storage does.
- **Runs the same container image** the repository builds, configured through environment
  variables.
- **Region:** requests come from Anthropic's backend, not from the user's phone, so a US region is
  the right default; the user's own location does not matter.

### Candidates

Smallest configuration that fits: 1 shared vCPU, 512 MB RAM, 1 GB of storage.

| Option | What it is | Monthly cost for this size | Backups | Fit |
|---|---|---|---|---|
| **Fly.io** | Runs Docker images as micro-VMs, with volumes, in many regions | 512 MB machine $3.69 + 1 GB volume $0.15 ≈ **$3.84**. Personal organizations with a bill under $5 are waived | Daily volume snapshots, 5-day default retention (1–60); first 10 GB free, then $0.08/GB | Good. Autostop must be turned off |
| **Railway** | PaaS deploying images or repositories, usage-based | $5 Hobby fee that includes $5 of usage; 512 MB RAM alone is ~$5 at $10/GB, so **~$5–7** | Not stated for Hobby; volumes capped at 5 GB on Hobby | Workable; the least clear on backups |
| **Render** | PaaS the user already knows from other work (whose account must not be used for this) | 512 MB web service $7 + disk $0.25/GB, or + managed Postgres from $6: **~$7–13** | Managed Postgres has point-in-time recovery (3 days on Hobby); a disk has no managed backups | Good and familiar, at about 2–3× the cost. A personal account is needed |
| **Hetzner VPS** | A plain Linux server; TLS, updates and the firewall are the user's job | Smallest available shared plan €5.49 + backups (reported at 20% of the server price; not confirmed on the official pages) ≈ **€6.6** | 7 daily backups of the whole server | Cheap in money but expensive in time: at 5–10 h/week, operating a server competes with building the product |

Ruled out: **Cloud Run** and similar scale-to-zero platforms (no volume, and the stream defeats
scaling to zero); **free tiers that sleep or reclaim idle instances** (sleep breaks the always-on
requirement); **the user's own machines** (not always on; the work machine belongs to the company).

### Reading so far

Fly.io fits every requirement at the lowest cost, runs the image unchanged, and keeps the
provider-specific parts in one `fly.toml`. Its risks are pricing churn and an uneven reliability
record. That is acceptable for one user if the off-site dump exists, because rule 3 makes
switching to another host a restore, not a rewrite. Render is the familiar fallback. Hetzner is
cheapest in money but has the highest ongoing time cost.

The database choice interacts with this: SQLite on a volume makes Fly, Railway and a VPS
equivalent, while managed Postgres favours Render or a separate database provider. Both decisions
belong to Phase 2.

Sources: [Fly.io pricing](https://docs.fly.io/about/pricing),
[Fly.io volume snapshots](https://fly.io/docs/volumes/snapshots),
[Fly.io 2026 pricing update](https://fly.io/pricing-update/),
[Render pricing](https://render.com/pricing),
[Railway plans](https://docs.railway.com/pricing/plans),
[Hetzner Cloud](https://www.hetzner.com/cloud/),
[Hetzner backups and snapshots](https://docs.hetzner.com/cloud/servers/backups-snapshots/overview/).

---

## Task 6 — Import mapping

Done 2026-11-18. Every tab of both spreadsheets was read in full, and the claims below were checked
with scripts, not by inspection: arithmetic of every derived column, date continuity, week and
phase numbering, applied targets against the reference table, inventory against the catalog, and
plan feasibility against inventory. Targets were traced back to the diet chat where the sheets
disagree. Raw values stay outside the repository; only structure and counts are recorded here.

### What the spreadsheets hold

| Tab | Rows | Grain | Importable as |
|---|---|---|---|
| Products | 68 | one product | catalog, after cleanup (D11–D14) |
| Inventory | 58 | one product or lot, current state only | **not imported**; opening balance from a recount (D10) |
| Weekly plan | 10 days | one product per meal, rolling window | not imported; overwritten every week, so only the current window exists (D8) |
| Shopping list | 0 | — | nothing to import |
| Diet log | 97 days, no gaps | **one day: kcal and protein totals** | legacy daily summaries (D9) |
| Body composition | 98 days, 1 blank | one measurement | measurements, cleanly |
| Strength log | ~145 rows over 42 dates | one exercise, highlights only | legacy session notes plus test results (D17) |
| Strength sessions | 26 | one watch session | sessions, after the duration fix (D1) |
| Cardio | 28 | one activity | activities, after D1–D3 |
| Climbing | 1 | one session | session |
| Flexibility | 3 | one assessment | assessments |
| References | — | baseline, phase targets, tests, checkpoints | program structure; targets **not** taken from here (D5) |

**There is no item-level intake history in the spreadsheets.** The diet log stores one total per
day; the per-product weights exist only in the chats, and the per-day total was summed by the LLM.
The plan, inventory and average columns are formulas, and every one of them checks out: 0
mismatches over 80 plan lines, the inventory, 97 log differences and the 7-day averages. **The
arithmetic the LLM did is in the typed inputs, chiefly the daily totals, and those cannot be audited
from the sheets.** Rebuilding them from the chats would mean an LLM pulling numbers out of
LLM-written text, which rule 1 excludes. So the diet history comes in as daily summaries marked as
legacy, never as entries.

### Provisional domain model

What the import and increment 1 need; types, keys and storage are Phase 2 decisions.

- **Product:** name, brand, category (staple, occasional, one-off, candidate), unit (g, ml, piece),
  nutrient basis (per 100 g or ml, or per piece) and **state of that basis** (as sold, thawed,
  prepared), kcal, protein, carbs (**nullable: unknown is not zero**), source (label, generic,
  third-party database, estimated) plus a free-text detail, package size, and conversions the user
  measured: thaw yield, density, piece weight.
- **Inventory movement:** purchase, consumption, adjustment, opening balance. Stock on hand is
  derived from the movements, never stored, so it cannot drift from what was eaten.
- **Plan:** a day with its *planned* day type; meal slots with time; planned items (product and
  quantity), or a free-text placeholder that carries no numbers ("eating out, log the real thing").
- **Intake entry** (new data only): date, meal, product or free item, quantity, provenance
  (weighed, label portion, estimated from photo, estimated from description).
- **Legacy daily summary** (import only): date, kcal, protein, provenance `legacy_llm_total`.
- **Day:** *actual* day type, flags (travel, atypical) and a note.
- **Target:** kcal per day type and protein, **effective from a date**, with an optional program
  block label (phase).
- **Body measurement:** timestamp, weight, fat %, muscle %, visceral fat, condition, and a flag for
  which one counts when there are several in a day.
- **Training session:** date, kind (strength, cardio, climbing), duration, work time, average and
  maximum heart rate, calories, source (watch, manual), legacy notes. Cardio adds distance, pace
  and cadence. Per-set logging is designed in increment 2, not here.
- **Assessment:** date, test, value, unit, protocol note. Covers strength tests and flexibility.

### Defect catalogue

Every defect the import must handle. "Count" is measured over the full tabs on 2026-11-18.

| # | Defect | Where | Count | Import handling |
|---|---|---|---|---|
| D1 | Durations in mm:ss stored as h:mm:ss (`45:18:00` means 45 min 18 s) | Cardio time from 2026-10-06; session work time from 2026-10-07 | 13 + 18 rows | Parse as mm:ss when the value has `:00` seconds and exceeds the total duration or a sane bound. A real h:mm:ss exists (`1:02:03`), so no blanket rule |
| D2 | "Not available" text in numeric columns | Cardio: elevation, cadence, heart rate, distance | most cardio rows since 2026-08-29 | Null, with the reason kept in the note |
| D3 | Signed descent stored as elevation | Cardio | 3 rows | Null; the meaning is not recoverable |
| D4 | A real zero indistinguishable from missing | A 0 kcal day in the diet log, confirmed in the chat as real; the blank body-composition day | 1 + 1 | Explicit null vs 0 |
| D5 | Reference targets stale | References lists targets that were never applied; the chat changed them without writing them back | 7 days differ; 1 day type ("strength + cardio") is in no table | Targets come from the per-day target columns of the diet log, collapsed into effective-dated ranges, not from References |
| D6 | Week and phase numbering inconsistent | The first week has 8 days, later weeks run Friday to Thursday; a program phase starts one day inside a week | 1 + 1 | Neither imported; both derived from the program start and the target ranges |
| D7 | Planned and actual day type in one field | Plan says strength, log says rest, on a holiday | 1 seen | Two fields: planned on the plan, actual on the day |
| D8 | Plan sheet layout | Notes shifted to other rows, total rows mixed in with data, blank rows that hold only a note, placeholders in the product column | throughout | Not imported (rolling window). Increment 1 must make total rows impossible: totals are queries |
| D9 | Daily totals not auditable | Diet log | 97 days | Legacy summaries with provenance; excluded from any accuracy claim |
| D10 | Inventory contradicts itself | Quantity 0 with a detail describing stock ("1 closed pack"); quantity 4 with "5 sachets"; the plan uses a product at quantity 0; duplicate rows for variants and lots; 7 rows without category | ~18 + 1 + 1 + 2 + 7 | Not imported. Opening balance comes from a **recount by the user** at cutover |
| D11 | Mixed nutrient basis | Products valued per prepared portion but stocked by dry weight, so inventory kcal is wrong by the dilution factor | 2 products | Basis state on the product, plus a conversion to the consumed state |
| D12 | Missing macros | Carbs blank (not zero) on 46 of 68 products; fat not tracked at all | 46 | Nullable fields; totals report coverage (for example "carbs known for 60% of grams"), never a silent zero |
| D13 | Source as free text | Variants of label, generic, estimated; a third-party app entry labelled "label" | 68 | Enum plus detail; reclassified once with the user |
| D14 | Conversions buried in notes | Thaw yields, milk density, slice and piece weights; yield written as "~50%" | ~10 products | Structured fields. They are user measurements, so the values move as written |
| D15 | Naming drift | One brand under two spellings; exercise names differ in case and accents; "TEST" or "Test S12 -" encoded in the exercise name | several | Normalization table confirmed by the user, not fuzzy matching |
| D16 | Blank row inside the catalog | Products | 1 | Skipped |
| D17 | Strength log is not set data | Sets, reps and load in one string; load means total, per hand or varies by set; elevation mixes cm and text; a correction stored as an exercise row; two watch sessions with no exercise rows; sessions dated by plan, not by when they happened | ~145 rows | Imported as text notes on each session. Only the test results (11 rows) become structured assessments, confirmed by the user. **Progression in increment 2 starts from those tests and new logging, not from parsed history** |
| D18 | Several measurements in a day, kept in a note | Body composition | 1 | Several measurements, one flagged as the one that counts |
| D19 | Products logged in pieces without a structured piece weight (added 2026-11-20, Phase 3 task 4) | Products | 6, 2 with no weight anywhere | A piece weight per product, decided by the user (`docs/03-requirements.md` R4.9) |

Clinical topics come up in the chats; none is imported (rule 4).

### Implications for Phase 2

- The import is a **one-shot, re-runnable script** that writes a review report: every row that was
  transformed or dropped, with the defect code. It is not an ongoing sync, because the sheets stop
  being written when the backend goes live.
- **Cutover needs two things from the user:** an inventory recount, which replaces D10, and one
  pass over the normalization and source tables (D13, D15) plus the extracted tests (D17).
- Increment 1 removes D1–D8 by construction: typed columns, derived totals, and movements instead
  of stock. That is the measurable claim to validate in Phase 5.
- Training history supports trends (sessions, heart rate, cardio pace, tests) but not progression
  rules. This sets expectations for increment 2.

---

## Task 8 — Targets: expenditure and healthy bounds

Researched 2026-11-18. In scope because **the diet agent computes the targets today**; the user
does not set them by hand. Increment 1 therefore has to compute them in code (rule 1), within
documented bounds (rule 4).

### What the agent does today (from the diet chats)

- **Prior:** at the start, a guessed range and a multi-week plan of targets per phase and day
  type, with protein fixed per phase.
- **Recalibration at checkpoints** every few weeks: TDEE = average intake + (change between
  the first and last 7-day weight averages × 7,700 kcal/kg ÷ days). A second variant split the
  change into fat and lean mass using the bioimpedance readings. The agent itself judged it
  inflated by hydration noise and blended the two variants by judgement.
- **Window hygiene by hand:** windows with atypical events were declared "dirty" and skipped.
- **Failure observed:** one checkpoint was computed on a spreadsheet read that silently truncated
  the rows; it was redone weeks later with a different export. This is rule 1 in practice.
- New targets = TDEE minus a chosen deficit, spread over day types. A target change agreed in the
  chat was not written back to the reference table (task 6, D5).

### Measured on the user's history: which estimator is stable

Three estimators of TDEE over rolling windows of the 97 days, all with 7,700 kcal/kg: the agent's
endpoint method, the least-squares slope of the raw daily weight, and the slope of an exponentially
smoothed trend (10% smoothing, as in the Hacker's Diet). **What this measures:** how much each
estimate jumps from one day to the next on the same inputs. **What it does not measure:** accuracy.
The intake totals are unaudited (D9), so no estimator here can be checked against a true value.

| Window | Endpoint 7-day (agent) | OLS on raw weight | OLS on smoothed trend |
|---|---|---|---|
| 21 days: mean jump per day | 138 kcal | 135 kcal | **45 kcal** |
| 28 days: mean jump per day | 87 kcal | 68 kcal | **28 kcal** |
| 42 days: mean jump per day | 53 kcal | 27 kcal | **15 kcal** |

- At equal window length, the smoothed trend is **about 3× steadier** than the agent's method. A
  28-day window on the trend is steadier than the agent's method on 42 days.
- The three methods agree on the level with each other, and all sit **above the agent's own
  figure**. Two known biases push in that direction: under-reported eating out (estimated meals), and the 7,700 kcal/kg
  factor, which overestimates the energy of weight lost in leaner people (Hall, 2008), more so as
  body fat falls. With this data alone it cannot be settled. The level stays an open question; the
  stability ranking does not depend on it.

### Proposed rules (inputs for Phase 2 and 3, not decisions)

| Rule | Value | Source |
|---|---|---|
| Prior until enough data | Mifflin-St Jeor RMR × an activity factor | Most often within 10% of measured RMR among the common equations (Frankenfield et al., 2005); weak for individuals, hence only a prior |
| Adaptive estimate | Average intake minus trend slope × energy density, on a ≥ 28-day window of the smoothed trend; the prior is replaced once there are 28 days | Measured above; trend method from Walker, *The Hacker's Diet* |
| Energy density of weight change | 7,700 kcal/kg as a documented upper bound; a body-fat-dependent value is a Phase 2 choice | Hall, 2008 |
| Windows with flagged days (travel, atypical) | Reported as flagged, not silently dropped: the weight trend carries their water shifts anyway | Design choice |
| Rate of loss | Target deficit sized for **0.5–1% of body weight per week**, never above 1% | Helms et al., 2014 |
| Calorie floor | Never below **1,500 kcal/day** for a man; anything under 800 kcal/day is out of the product entirely | NHLBI Expert Panel, 2013 (1,500–1,800 kcal/day for men; VLCDs only under medical supervision) |
| Protein | Minimum **1.6 g/kg** body weight; default ceiling 2.2 g/kg. In a deficit, up to 2.3–3.1 g/kg of fat-free mass, but fat-free mass comes from bioimpedance, so the bound uses body weight | Morton et al., 2018; Helms et al., 2014 |
| Fat | 15–30% of energy in contest-style dieting, 20–35% for general adults | Helms et al., 2014; IOM DRI (AMDR) |
| Adjustment cadence | At most one change per 2 weeks, with a capped step | Design choice, to keep noise from steering the targets |

**Consequence for increment 1:** the fat bound cannot be checked, because fat is not tracked
(task 6, D12). The catalog needs fat from the labels, which the user's labels already carry.

The user's protein target and cap sit inside these bounds. Medication interactions and clinical conditions are out of scope (rule 4).
The bounds are generic population guidance; they do not replace the user's physician.

Sources: [Frankenfield et al., 2005](https://pubmed.ncbi.nlm.nih.gov/15883556/),
[Hall, 2008](https://pubmed.ncbi.nlm.nih.gov/17848938/),
[Helms et al., 2014](https://pmc.ncbi.nlm.nih.gov/articles/PMC4033492),
[Morton et al., 2018](https://pubmed.ncbi.nlm.nih.gov/28698222/),
[NHLBI / AHA-ACC-TOS 2013 guideline](https://www.ncbi.nlm.nih.gov/books/NBK278952/),
[Walker, The Hacker's Diet](https://fourmilab.ch/hackdiet/www/subsection1_4_1_0_8.html).

---

## Task 7 — Training progression

Researched 2026-12-11 for increment 2. Rule 1 applies to training as to diet: the next session's
load, repetitions or variation come from rules in code, never from the model. Every citation was
read in Europe PMC (abstract, or full text where noted); a rule without a source is marked
**convention**. Adopted as written in ADR 0007 (2026-12-11).

### Rule sets

| Id | Rule, as code | Source | Evidence |
|---|---|---|---|
| L1 | **Double progression.** Rep range `[r_min, r_max]` at load `W`: when every working set reaches `r_max` (+1 or 2), the next load is `W × (1 + p)`, `p` in 2–10%, rounded down to the equipment's step; otherwise keep `W` and add a repetition where a set fell short | ACSM position stand, 2009 (repeating Kraemer et al., 2002): "2–10% increase in load … when the individual can perform the current workload for one to two repetitions over the desired number" | Consensus |
| L2 | **Repetitions at a fixed load are a valid progression**, so a load that cannot rise progresses by repetitions | Plotkin et al., 2022 (full text): 8 weeks, 43 trained subjects, load vs repetition progression gave equal hypertrophy and slightly more strength for load | One RCT, lower body |
| L3 | **RIR adjustment.** RPE = 10 − RIR. Per 0.5 RPE above the target range, −2% load; below it, +2%; a missed repetition counts as RPE 10 and −4% more | Zourdos et al., 2016 (scale); Helms et al., 2018 (full text, the adjustment table) | One RCT protocol |
| L3b | RIR estimates are poor far from failure and for novices; error is about ±1 repetition near failure | Helms et al., 2016 (full text); Refalo et al., 2024 | Review; validation study |
| L4 | **Equipment step.** Increment = max(the equipment's step, 2% × `W`); when the step is above 10% × `W`, as with fixed dumbbells or a vest, hold `W`, progress by repetitions, and after the jump restart at `r_min` | — | **Convention**, from L1 and L2 |
| B1 | **Variation ladder.** An ordered list of variations, each with a rep range. Advance when every working set reaches `r_max` in 2 consecutive sessions; start the next at `r_min`, and revert if it falls short of `r_min − 2`. Two consecutive sessions under `r_min` step back one variation | Ladders build strength comparable to loaded pressing: Kotarsky et al., 2018 (abstract; its advancement criterion was not readable); Calatayud et al., 2015; Kikuchi and Nakazato, 2017 | Small RCTs for ladders; every threshold is **convention** |
| B2 | **Added weight** on a bodyweight exercise is L1 with `W` the added load, started once the bodyweight version reaches `r_max` | — | **Convention** |
| B3 | **Assistance bands** are an ordinal, never kilograms (their tension is not linear): advance to a lighter band by B1, and past the lightest to the unassisted variation at `r_min` | — | **Convention** |
| B4 | **Timed holds** treat seconds as repetitions, with `[t_min, t_max]` and B1; tempo is part of the variation, not a free number | — | **Convention** |
| S1 | **Stall:** no progress in the exercise's key measure across `N` consecutive exposures, `N = 3` by coaching practice | Rogerson et al., 2024 (survey: deloads "when performance stalled", no number) | **Convention** |
| S2 | **Deload:** one week with volume cut (sets × 0.5 to 0.75), the same exercises, load −10% or RIR +2, then resume from the values before it | Bell et al., 2023 (Delphi, full text: "universal agreement that training volume should be decreased"); Rogerson et al., 2024; De Marco et al., 2024 (coach survey: 0–25% cuts most common) | Consensus and surveys |
| S3 | **No mandatory scheduled deload.** A full week off at mid-block left hypertrophy unchanged and reduced lower-body strength gains | Coleman et al., 2024 (full text) | One RCT |
| R1 | **Running:** a session no longer than 1.10 × the longest run of the last 30 days; the weekly 10% rule has no support | Frandsen et al., 2025 (cohort of 5,205 runners, single-session spikes over 10% raised injury hazard); Buist et al., 2008 (RCT: a 10%-rule program did not lower injuries); Nielsen et al., 2014 (cohort; suggests under 30% a week) | Large cohort; one RCT against the weekly rule |

Climbing and flexibility: nothing found that defines a progression rule; they are logged without
one.

### Running, researched 2026-12-16 (increment 2, task 4a)

Increment 2 plans runs onto the watch (architecture §7, decided 2026-12-16), so R1 alone is not
enough: each run type needs a duration, an intensity and a progression. Read in Europe PMC
(abstracts; full text not available for these).

| Id | Rule, as code | Source | Evidence |
|---|---|---|---|
| R2 | **Intensity from the user's own zones, in bpm.** Every target is printed in bpm from the heart-rate settings on the watch; the easy cap is the top of zone 2. Fixed percentages of maximal heart rate misplace the individual thresholds, so a threshold measured in a test replaces them when one exists | Jamnick et al., 2020 (review: fixed % of maximal anchors "has little merit for eliciting distinct" intensity domains); MacIntosh et al., 2021 (same point; thresholds move with training, so reassess); Nuuttila et al., 2025 (165 recreational runners: fixed anchors estimate the lactate thresholds with sizeable error, best from speed) | Reviews and one cross-sectional study against the convention; the zones themselves are **convention** |
| R3 | **Most running is easy.** At most 2 runs a week above zone 2; the rest at or under the easy cap. No strict polarized split is enforced | Seiler and Kjerland, 2006 (elite juniors: ~75% of sessions under the first threshold, observational); Silva Oliveira et al., 2024 (meta-analysis, 17 studies: polarized better for VO2peak, mainly in highly trained athletes, equal for time trials); Rosenblat et al., 2025 (network meta-analysis of individual data: recreational athletes may gain more from a pyramidal distribution) | Observational and meta-analyses; the number of hard runs is **convention** |
| R4 | **Easy runs progress by duration:** +5 min when every easy run of the last week stayed under the cap for its main part, up to a configured maximum; otherwise hold | — | **Convention**, bounded by R1 |
| R5 | **Long run progresses by distance** toward a configured target distance, each one at most 1.10 × the longest run of the last 30 days (R1), then holds there; pace work comes after the target, as the user plans it | Frandsen et al., 2025 (R1) | Large cohort for the bound; the order **convention** |
| R6 | **Intervals:** 4 × 4 min at 90–95% of maximal heart rate with 3 min of active recovery at about 70%, after a warm-up. Progress by one repeat when every repeat reached the target band and the recovery came back under its bound, up to 6; then hold | Helgerud et al., 2007 (RCT, 40 moderately trained men: 4 × 4 improved VO2max more than the same work at 70% or 85% of maximal heart rate) | One RCT for the session; progression **convention** |
| R7 | **Weekly distance:** no week more than 30% above the one before | Nielsen et al., 2014 (874 novice runners: more than 30% over two weeks raised distance-related injuries, HR 1.59, 95% CI 0.96–2.66; exploratory) | One cohort, not significant; **convention** that leans on it |
| R8 | **Stop criteria are numbers:** above the easy cap, slow down or walk until 8 bpm under it; in intervals, end the session's remaining repeats when a recovery does not come back under its bound | — | **Convention**; the user asked for objective criteria |

Reading: the evidence fixes the shape (mostly easy, a little hard, intervals near maximal heart
rate, bounded jumps in distance) and leaves the thresholds to convention, as for strength. The
weakest link is the zones: they come from fixed percentages until a threshold test exists.

Sources: [Jamnick et al., 2020](https://europepmc.org/article/MED/32729096),
[MacIntosh et al., 2021](https://europepmc.org/article/MED/34630133),
[Nuuttila et al., 2025](https://europepmc.org/article/MED/40088270),
[Seiler and Kjerland, 2006](https://europepmc.org/article/MED/16430681),
[Silva Oliveira et al., 2024](https://europepmc.org/article/MED/38717713),
[Rosenblat et al., 2025](https://europepmc.org/article/MED/39888556),
[Helgerud et al., 2007](https://europepmc.org/article/MED/17414804),
[Nielsen et al., 2014](https://europepmc.org/article/MED/25155475).

### Reading

- The evidence fixes the shape (progress repetitions within a range, then load or variation;
  bound each step; cut volume on a stall) and leaves almost every threshold to convention. The
  rules therefore carry their parameters per exercise, stored with each prescription so a past
  recommendation stays reproducible, as target sets do for diet.
- Equipment with few discrete loads makes L2 and L4 the common case, not the exception: the
  model needs the available loads per implement, in its own unit (kilograms or pounds).
- L3 needs RIR logged per set. Logging it is cheap and useful; steering by it is optional and
  bounded (only at RIR ≤ 4, at most ±5% per session, **convention**).
- Drop sets and max tests are logged as their own set types and excluded from the progression
  measure, or they would read as stalls and records.
- Bounds for rule 4: load steps never above 10%, running sessions never above 10% over the
  30-day longest run, and a stall leads to less volume, never more.

Sources: ACSM 2009, [doi:10.1249/MSS.0b013e3181915670](https://doi.org/10.1249/MSS.0b013e3181915670);
Kraemer et al. 2002, [doi:10.1097/00005768-200202000-00027](https://doi.org/10.1097/00005768-200202000-00027);
Plotkin et al. 2022, [doi:10.7717/peerj.14142](https://doi.org/10.7717/peerj.14142);
Zourdos et al. 2016, [doi:10.1519/JSC.0000000000001049](https://doi.org/10.1519/JSC.0000000000001049);
Helms et al. 2016, [doi:10.1519/SSC.0000000000000218](https://doi.org/10.1519/SSC.0000000000000218);
Helms et al. 2018, [doi:10.3389/fphys.2018.00247](https://doi.org/10.3389/fphys.2018.00247);
Refalo et al. 2024, [doi:10.1519/JSC.0000000000004653](https://doi.org/10.1519/JSC.0000000000004653);
Kotarsky et al. 2018, [doi:10.1519/JSC.0000000000002345](https://doi.org/10.1519/JSC.0000000000002345);
Calatayud et al. 2015, [doi:10.1519/JSC.0000000000000589](https://doi.org/10.1519/JSC.0000000000000589);
Kikuchi and Nakazato 2017, [doi:10.1016/j.jesf.2017.06.003](https://doi.org/10.1016/j.jesf.2017.06.003);
Bell et al. 2023, [doi:10.1186/s40798-023-00633-0](https://doi.org/10.1186/s40798-023-00633-0);
Coleman et al. 2024, [doi:10.7717/peerj.16777](https://doi.org/10.7717/peerj.16777);
Rogerson et al. 2024, [doi:10.1186/s40798-024-00691-y](https://doi.org/10.1186/s40798-024-00691-y);
De Marco et al. 2024, [doi:10.1519/JSC.0000000000004932](https://doi.org/10.1519/JSC.0000000000004932);
Buist et al. 2008, [doi:10.1177/0363546507307505](https://doi.org/10.1177/0363546507307505);
Nielsen et al. 2014, [doi:10.2519/jospt.2014.5164](https://doi.org/10.2519/jospt.2014.5164);
Frandsen et al. 2025, [doi:10.1136/bjsports-2024-109380](https://doi.org/10.1136/bjsports-2024-109380).

---

## Task 9 — Android client and watch data

Researched 2026-12-11 for increment 3: a native client that logs strength sessions per set
offline and syncs later, plus whether the user's watch (a Garmin) can feed it. Claims marked
*(unverified)* rest on a single third-party source or on inference; the rest were read at the
cited source that day.

### Stack

| Layer | Choice | Maintainer | Why over the alternative |
|---|---|---|---|
| Language and UI | Kotlin + Jetpack Compose | JetBrains (Kotlin Foundation) / Google | The official docs, samples and codelabs for Room, WorkManager and Health Connect all assume it. Compose Multiplatform (JetBrains) pays off only with a second platform; Flutter (Google) and React Native (Meta) reach Health Connect and WorkManager through community plugins |
| Local database | Room 2.8 | Google | Integrates with Flow, Compose and WorkManager in every sample. SQLDelight (Block) is SQL-first and would feel closer to SQLAlchemy Core, with fewer Android docs |
| Sync | Outbox table + WorkManager | Google | See below |
| HTTP and JSON | Ktor client + kotlinx.serialization | JetBrains | No annotation processors; Retrofit + OkHttp (Block) is the equal alternative |
| Authorization | Authorization code + PKCE on Custom Tabs (`androidx.browser`) with an App Link redirect, about 200 lines | Google | AppAuth-Android (OpenID Foundation) has had no release since 0.11.1 (2021-12-22) and a maintainer states no release date; Credential Manager does not run a code flow against a third-party server *(from its docs' scope)* |
| Shared arithmetic | A pure-Kotlin module that reads `test_vectors/` as test resources, one JUnit 5 dynamic test per case, decimal arithmetic with the reference's rounding | JetBrains / JUnit (community) | Runs on the JVM with no emulator, against the same vectors as Python (ADR 0002) |
| Distribution | Install with Android Studio or `adb` | — | Publishing on Play is not needed |

Play requires target API 36 for new apps and updates since 2026-08-31; Room 2.8 needs minSdk 23.
Google's developer verification for sideloaded apps started on 2026-09-30 in a few countries and
goes global "2027 and beyond"; installs over `adb` keep working, and a free limited-distribution
account covers installs to a few devices if enforcement reaches the user's country. Sources
disagree on that account's device limit (20 or 50).

### Offline-first

Every set gets a client-generated UUIDv7, written to Room in the same transaction as an outbox
row. A unique `CoroutineWorker` constrained to a connected network drains the outbox in batches,
with exponential backoff, and the UUID is the idempotency key, the same `key` contract the MCP
write tools already have, so a retry never writes twice. Reference data (exercises, plans) is
pulled with a server cursor. Conflicts: one user and one device, so the phone owns the session
rows and the server owns reference data; deletes are tombstones. No CRDTs or vector clocks.

### Authorization

The app is one more client of the authorization server of ADR 0005: a pinned client document with
its App Link redirect, added to the allowlist, and a refresh-token lifetime long enough to cover
offline gaps. A static device token would be simpler but bypasses the audited flow for a client
that holds the same data.

### Watch data

- **Health Connect:** Garmin Connect writes to it since mid-2025: activity calories, distance,
  heart rate, speed, steps and cadence, plus sleep and weight; training load, HRV status and
  similar metrics are not shared *(the type list is from a press article citing Garmin's FAQ,
  which refused automated reads)*. Nothing shows Garmin filling Health Connect's per-set fields
  (`ExerciseSegment` repetitions and weight) *(unverified; probably not)*. Reads default to 30
  days before the first grant; a history permission lifts it. The lag depends on when the watch
  syncs with Garmin Connect *(undocumented)*.
- **Garmin Connect Developer Program, Personal tier:** for an individual's own data,
  non-commercial, key generated in Garmin Connect without approval, pull-only Activity API with
  JSON and FIT files, access tokens of 24 hours without refresh tokens, and a key that expires
  after 30 days to a year. Pulled by the backend, it needs no phone and no 30-day window. The
  FIT files it returns keep the strength sets (measured, see below); the program reportedly
  paused most of 2026 and reopened on 2026-10-21 *(third-party source)*.
- **Connect IQ** would log sets on the watch itself, in Garmin's own language; out of scope.

### Watch spikes (2026-12-11 and 2026-12-14)

Run against the user's own account; the sessions and their figures stay in the private data
repository. What they established:

- **Reading.** The Personal API is read-only (its 28 endpoints are all GET). Its JSON carries
  only per-activity totals; the FIT file of a strength activity carries each set (message 225:
  repetitions, weight, duration) with the exercise the watch guessed, often "unknown".
- **Writing** is possible only through python-garminconnect (cyberjunky, MIT, community), which
  logs in with the account's password and MFA and keeps tokens: it uploads and schedules a
  structured strength workout, reads an activity's sets, and replaces them
  (`set_activity_exercise_sets`, replace-all). No official write path exists for an individual:
  the Training API is for companies, and copying a FIT workout over USB was not tried.
- **A structured workout labels the sets.** When the session runs as an uploaded workout, every
  active set carries the step's exercise, repetitions and weight, and its step index; rests are
  their own sets. Drop-set segments and per-side sets come out as separate sets, as the steps
  were written. The watch also counts repetitions, more reliably when it knows the exercise but
  still often wrong; the user corrects them on the watch during the set, so what syncs is right.
- **Limits of the watch.** Weights take 0.5 kg steps, so the watch's record is rounded and the
  exact load has to live in the backend. Sets have no notes: a note goes in the workout step,
  which the watch shows, or in the activity's description. A timed step ends early on the lap
  button but cannot be extended, so a hold needs a short timed transition before it. An exercise
  name must exist in Garmin's list; one without an exact match goes in as its generic category
  plus a note rather than the closest name.
- **Risks.** The library is unofficial. The Developer Program agreement forbids reverse
  engineering (4(i)) and scraping clients (4(j)) and ends automatically on a breach (9.4), which
  could cost the Personal key; Garmin's consumer terms could not be read. In practice, repeated
  failed logins trigger blocks of 48 hours or more (HTTP 429), and a Garmin change broke the
  library in March 2026. The user accepted this risk on 2026-12-14; the fallbacks are correcting
  sets afterwards with the same library, then manual entry.

### Reading

The watch, running a structured workout, already logs each set offline with the right exercise,
repetitions and weight, which is most of what increment 3 was for. Increment 2 therefore reads
the logged sets from the watch through the backend and plans sessions onto it. Whether a phone
client is still needed, and for what, is an open question for increment 3. Health Connect stays
the fallback for heart rate and duration.

Sources: [Play target API](https://developer.android.com/google/play/requirements/target-sdk),
[Room releases](https://developer.android.com/jetpack/androidx/releases/room),
[developer verification (2026-03)](https://android-developers.googleblog.com/2026/03/android-developer-verification-rolling-out-to-all-developers.html),
[verification help](https://support.google.com/android-developer-console/answer/16561738),
[AppAuth-Android](https://github.com/openid/AppAuth-Android),
[Health Connect newsletter (2025-08)](https://developer.android.com/health-and-fitness/community/newsletters/2025/08),
[Garmin and Health Connect](https://www.androidcentral.com/wearables/garmin/heres-everything-garmin-will-and-wont-share-with-google-health-connect),
[ExerciseSegment](https://developer.android.com/reference/kotlin/androidx/health/connect/client/records/ExerciseSegment),
[Health Connect reads](https://developer.android.com/health-and-fitness/guides/health-connect/develop/read-data),
[Garmin developer program](https://developer.garmin.com/gc-developer-program/overview),
[Personal tier FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq/).

---

## Open questions

1. ~~**Authorization server**~~: answered by ADR 0005 (2026-11-18) and spike 4a (2026-11-19).
2. ~~**Hosting**~~: answered by ADRs 0003 and 0004 (2026-11-18).
3. **Import cutover**: when to freeze the sheets and run the import, given that the inventory
   recount has to happen the same day. Phase 4 scheduling; mapping and defects are in task 6.
4. **Canonical-entry policy** for foods outside the user's catalog. Still relevant, now for the
   fallback path only.
5. **Energy density of weight change**: 7,700 kcal/kg for now (`docs/02-architecture.md` §5,
   2026-11-18), recorded with every target set and revisited with data. The TDEE level it implies
   runs above the diet agent's figure; that stays an open assumption.
6. **What does the phone client of increment 3 cover?** ADR 0001 gives it two jobs: offline
   set-by-set logging and charts. The watch now covers the first when it runs a structured
   workout (task 9, watch spikes), so logging may shrink to what the watch misses (RIR, notes,
   weigh-ins, meals without the chat). Charts and statistics still need it. The scope is decided
   before increment 3 starts (corrected 2026-12-16: the question had dropped the charts).
