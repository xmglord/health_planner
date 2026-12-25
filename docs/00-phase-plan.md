# Phase Plan and Current State

Working document. Records where the project stands so the state is recoverable from the repository
instead of re-derived. Closed decisions live in `CLAUDE.md` and `docs/adr/`, not here.

**Last updated:** 2026-12-24 — Phase 4: increment 1, diet over MCP, is done; increment 2, training
over MCP, has its strength rules in code and its requirements in draft.

---

## What changed on 2026-11-17

The project paused after 2026-08-12, blocked on a hand-collected meal set. Meanwhile the real
workflow evolved and produced three months of daily data. Reviewing that data (see
`docs/01-research.md`, "Current workflow") reframed the problem: the missing piece is not a
free-text parser but a domain backend that keeps the books the LLM keeps today. ADR 0001 records
the new direction: a domain backend exposed over MCP first, diet first, an Android client second.

Planning assumption: **5-10 h/week**. Phases stay gated, but documents are kept to what the next
decision needs.

---

## Phases

Each phase ends with an explicit approval gate. **Do not advance without the user's explicit
approval.** On closing a phase: summary of what was decided, open assumptions, and what is needed
from the user to continue.

| Phase | Deliverable | Status |
|---|---|---|
| 0 — Framework | Decisions recorded in `CLAUDE.md` | ✅ closed 2026-08-12; client and inference decisions superseded by ADR 0001 |
| 0.5 — Baseline | Measured cost of the current workflow | ✅ replaced by the review of the existing chat and spreadsheet history |
| 1 — Research | `docs/01-research.md`, re-scoped below | ✅ closed 2026-11-18; tasks 2, 7 and 9 deferred on purpose (see below) |
| 2 — Architecture | `docs/02-architecture.md` + ADRs. Backend stack, database, schema, hosting | ✅ closed 2026-11-19 |
| 3 — Requirements | `docs/03-requirements.md`, starting with the diet increment | ✅ closed 2026-11-20 |
| 4 — Implementation | Vertical increments: diet over MCP → training over MCP → Android client | ▶️ open 2026-11-20; increment 1, diet over MCP, done 2026-12-11 |
| 5 — Validation | Against the measured current workflow | pending |

The separate infrastructure-template repository from Phase 0 stays sequenced after Phase 2, but a
remote MCP server needs hosting from the first increment, so its first version lives in this
repository and is extracted later.

---

## Phase 4 — increment 1, diet over MCP

Each slice is vertical: deployed, reachable from Claude, tested in CI, and documented when it
lands, never a layer on its own. The definition of done is `docs/03-requirements.md` §7; the
slices are the order of getting there, so the riskiest parts run against the real client first.

| # | Slice | Done when | Status |
|---|---|---|---|
| 1 | **Walking skeleton**: the tooling choices of ADR 0002 (each with its comparison), the container, CI, pre-commit, Alembic with the schema, the authorization server of ADR 0005, Litestream and the CI restore test, deployed on the chosen subdomain with one tool, `get_day` | Claude web, mobile and Claude Code call `get_day` through CIMD on the subdomain; D4–D9 hold for what exists | ✅ 2026-11-20: done; D4–D9 checked for what exists (see slice 1 below) |
| 2 | **Day totals and logging**: the vector suites in Python, `search_products`, `log_intake`, `correct_entry`, `propose_product`, `confirm_product` | The vector suites pass; a real meal is logged from the chat and corrected | ✅ 2026-11-20: done; see slice 2 below |
| 3 | **Plan**: templates, `save_plan`, `propose_plan` with the solver, `confirm_planned` | S1 steps 2, 3, 5 and the confirmation of 6 pass end to end; the rest of S1 (body, stock-out, closing) with slices 4 and 5 | ✅ 2026-11-20: done; see slice 3 below |
| 4 | **Pantry**: movements, `get_inventory`, `record_purchase`, `recount`, `record_stock_out`, `get_shopping_list` | The pantry steps of S1 (4), S2 (5, 6, 8, 9) and S5 (1, 2) pass end to end; S2 as a whole with slice 5 | ✅ 2026-11-20: done; see slice 4 below |
| 5 | **Body and day**: `log_body_measurement`, `update_day`, the day cutoff, the protein bound | S3–S5 pass end to end; D1 holds | ✅ 2026-11-20: done; D1 and D2 hold; see slice 5 below |
| 6 | **Import**: the synthetic workbooks, the report, the overrides, the recount list | D3 holds on the synthetic and the real exports | ✅ 2026-11-20: done; D3 holds; see slice 6 below |
| 7 | **Evaluation**: the pilot of R6.20, the runner, the labelled set, the acceptance run | D11 holds | ✅ 2026-11-21: closed with D11 measured, not passed (tool choice 93.5% at worst, against 95%), accepted by the user with the gap; see slice 7 below |
| 8 | **Cutover and real use**: the restore rehearsal, the cutover of §4.3, 14 days of use | D5, D10 and D12 hold; increment 1 is done | ✅ 2026-12-11: cutover 2026-11-26; D12 passed with two checks unmeasured; see below |

## Where increment 1 stands

The detailed log of each slice, with what was measured on the user's real days, lives in the
private data repository; this section keeps only what the design depends on.

- **Slices 1–5** built the walking skeleton and the tools slice by slice, each deployed and called
  from Claude web, mobile and Claude Code before it closed: the authorization server of ADR 0005,
  Litestream with its restore test in CI, logging and corrections, plans with the solver, the
  pantry, weigh-ins and the day cutoff.
- **Slice 6** imported the old spreadsheets: a dry run that writes a review report, normalization
  overrides the user confirmed, and an inventory recount at cutover (requirements §4).
- **Slice 7** replayed a labelled set of real conversations against the tools (requirements §6).
  D11 was measured, not passed: tool choice stayed a little under its 95% threshold, and the user
  accepted the gap. Real use (D12) watches the same failure modes.
- **Slice 8:** the restore was rehearsed on a throwaway app, the cutover ran on 2026-11-26, and the
  old sheets were archived read-only. Since then the chat writes only through these tools. Changes
  made during real use, each with its requirement:
  - timestamps returned with their time zone and planned times as wall-clock `HH:MM`, after a
    client rejected the tool's own output schema;
  - a planned day type that needs no template (`update_day`);
  - label values on a per-portion basis stored per 100 by the server (R4.12);
  - manual target sets written by an operator command with a recorded reason, never by the chat
    (migration 0007);
  - products counted in pieces logged with their measured weight and the pieces eaten, and the
    weight trend with moving averages (R2.18–R2.20, migration 0008).
- The host-move test in CI, which failed about one run in five, has waited for Litestream to
  initialize before seeding since 2026-11-28; the next 17 runs passed, which closes it
  (2026-12-03). The production limit behind it stays in `docs/runbook_restore.md`.

- **D12** passed on 2026-12-11 (`docs/03-requirements.md` §7.4, amendment of that date): every
  day of the period logged and closed in the backend, nothing outside it, and the quick
  corrections classified with the user. Server time and errors per tool went unmeasured, because
  the request log is not kept beyond the platform's last lines; the user accepted that. The diet
  backend stays in daily use. An audit of the chat export the same day confirmed the verdict and
  found three numbers the model derived in the chat, recorded in the amendment.

- Since 2026-12-11 the request log is kept on the volume for 35 days, with each refusal's code,
  and `request-stats` measures server time and errors per tool (R5.21, amendment of that date).

**Open:**
- The Android client (increment 3) was started on 2026-12-24 at the user's request, ahead of
  increment 2: ADR 0009 (accepted), requirements §9 (draft), the phone's API and a first app for
  diet, tested against the real server but not on a phone. Not deployed or installed. Whether the
  phone also logs training sets is open question 6 of `docs/01-research.md`, since the watch does.

---

## Phase 4 — increment 2, training over MCP

Started 2026-12-14. Same method as increment 1, kept to what the next decision needs: research,
an ADR, architecture, requirements, then vertical slices. Decided by the user on 2026-12-14:

- Sets are logged **on the watch**, running a structured workout the backend planned; the backend
  reads them back after the session, and the chat adds only what the watch lacks (RIR, notes).
- Calls to Garmin run **in the backend on Fly**, if a spike shows the tokens work there;
  otherwise from a local command.
- The history imported is the watch's structured sets only, not the old free-text log.

| # | Task | Depends on | Status |
|---|---|---|---|
| 1 | **Research**: record the watch spikes (`docs/01-research.md`, task 9) | — | ✅ 2026-12-14 |
| 2 | **Spike 5**: Garmin from Fly — read an activity, upload, schedule and delete a workout from a throwaway Fly app with tokens from a local login, again a day later; measure token life, MFA prompts and 429s | — | ✅ 2026-12-16: passed. Both runs did all eight steps with no MFA, password prompt or 429; the second, after the access token had expired, refreshed it on Fly. App destroyed |
| 3 | **ADR 0008**: the Garmin path — the pinned community library and its accepted risk, where it runs, the fallbacks, the labelling conventions | 2 | ✅ 2026-12-16: accepted, reviewed with the user in three parts |
| 4 | **Architecture** of increment 2 (`docs/02-architecture.md`): exercise catalog with its Garmin mapping, variation ladders, implements and their loads, prescriptions with their parameters, planned sessions, logged sets with their origin; invariants; MCP tools; the import | 3 | ✅ 2026-12-16: section 7, reviewed with the user in four parts and approved; tool count left to the agent evaluation |
| 4a | **ADR 0007 amendment**: running rules with sources (easy, long and interval runs: duration, intensity in bpm, progression, under the 1.10 × cap) and drop-set segments progressing by their own repetitions | 4 | ✅ 2026-12-16: running rules R2–R8 in `docs/01-research.md` task 7; amendment accepted by the user, intervals as the source's protocol |
| 4b | **Spike 6**: a structured running workout with heart-rate targets uploaded and scheduled through the client, run on the watch and read back | 3 | ✅ 2026-12-24: `spikes/garmin_run/`; upload, readback, schedule and delete, then an easy run on the watch with alerts on the range, read back with laps matched to steps and a series per second |
| 5 | **Requirements** of increment 2 (`docs/03-requirements.md`): scenarios, tool contracts, ADR 0007 test vectors, import, a small agent evaluation, definition of done with real use | 4, 4a, 4b, approved by the user | ▶️ Strength (§8) approved by the user on 2026-12-25, with its vectors, reference and domain code. Runs can be written now that 4b passed |
| 6 | **Slices** of strength: (a) program, proposal, plan and manual log, end to end without the watch; (b) the Garmin adapter: send, read, match, confirm; (c) the import; (d) the phone's training tab, after its sketch is agreed; (e) the agent evaluation and four weeks of use | 5 | ▶️ (a) and (b) built 2026-12-25, with the tools off until the program is loaded; (b) tried only against a fake Garmin; the sketch of (d) agreed that day; the rest pending |

### Phase 3 gate summary (2026-11-20)

- **Decided:** `docs/03-requirements.md` §1–7, reviewed with the user section by section: five
  real-day scenarios, seventeen tool contracts, shared test vectors (59 cases in
  `test_vectors/`), the import and cutover, the non-functional requirements (including a protein
  ceiling bounded by 2.5 g/kg and 35% of energy, and the replica relying on R2's encryption), the
  agent evaluation with its thresholds, and a definition of done ending in 14 days of real use.
- **Open assumptions:** the NOM-051 field list, written from memory, is checked against a real
  label; the evaluation's cost and subscription share are unmeasured until the pilot; the imported
  targets stay in force until `propose_targets`; the Phase 2 assumptions (TDEE level at
  7,700 kcal/kg, Fly's pricing, Google app verification) still hold; the EFSA and WHO primary
  texts were not read.
- **Needed from the user:** the tooling choices and the accounts (Fly.io, the R2 bucket and token,
  the Google Cloud OAuth client) for slice 1; the subdomain at the first deploy; the plan and
  runner after the pilot; the label review; the cutover date and the recount.

## Phase 3 — task breakdown

Deliverable: `docs/03-requirements.md`, scoped to **increment 1, diet over MCP**. Each requirement
is a testable statement that names how it is verified. The architecture (`docs/02-architecture.md`)
says what the system is; this phase says what it must do and how increment 1 is accepted. Ordered
so the user's daily loop comes first and the definition of done last.

| # | Task | Inputs | Status |
|---|---|---|---|
| 1 | **Daily-loop scenarios**: plan, confirm as planned, log the unplanned (including a photo estimate), pantry, weigh-in, review. Each is an end-to-end acceptance scenario taken from a real day in the chat export. Expected numbers are derived from catalog values by a script, never by an LLM | Task 3; architecture §2 and §4 | ✅ 2026-11-19: five scenarios reviewed step by step with the user, 17 requirements in `docs/03-requirements.md` §1 |
| 2 | **Tool contracts** for the seventeen tools of increment 1: input and output schemas, errors, idempotency, and the invariants each one enforces | Architecture §2 and §4 | ✅ 2026-11-19: 17 tool contracts and 16 requirements in `docs/03-requirements.md` §2, reviewed with the user group by group |
| 3 | **Shared test vectors**: the format, and a first set for the day total with coverage, unit conversions, the weight trend and the estimator | ADR 0002; architecture §3 and §5 | ✅ 2026-11-20: format, 12 requirements and 57 cases (59 since task 4) in `docs/03-requirements.md` §3 and `test_vectors/`, reviewed with the user |
| 4 | **Import and cutover**: handling of each defect class, the review report, the recount procedure, and what the user reviews | Task 6 | ✅ 2026-11-20: 12 requirements in `docs/03-requirements.md` §4, reviewed with the user; new defect D19, the full NOM-051 label in the catalog |
| 5 | **Non-functional**: authorization (ADR 0005 and the spike 4a carry-overs), latency budgets, backup and restore targets, logs without health data in the clear, cost, and a sourced upper bound for the protein ceiling (R2.6) | ADRs 0003–0005; tasks 4, 4a and 5 | ✅ 2026-11-20: 23 requirements in `docs/03-requirements.md` §5, reviewed with the user; protein ceiling bounded by 2.5 g/kg and 35% of energy; replica relies on R2's encryption |
| 6 | **Agent evaluation**: a scenario set drawn from the chats, what counts as a correct tool choice, and the pass threshold. Its result decides whether tools merge or split | Architecture §4 | ✅ 2026-11-20: 20 requirements in `docs/03-requirements.md` §6, reviewed with the user; ~120 real turns, Opus 5.5 at acceptance, runner on the API or Claude Code headless, chosen after a Phase 4 pilot |
| 7 | **Definition of done for increment 1**: deployed on the subdomain, CI with tests and the restore test, pre-commit, cutover done, and a period of real use | `CLAUDE.md`, "Rigor" | ✅ 2026-11-20: 14 items in `docs/03-requirements.md` §7, reviewed with the user; 14 days of real use |

### Phase 2 gate summary (2026-11-19)

- **Decided:** Python 3.13 on `mcp` 2.x (ADR 0002); SQLite with Litestream to R2 and the restore
  tested in CI (ADR 0003); Fly.io behind a subdomain of `xmglord.com`, ~$4.70/month (ADR 0004); an
  in-process authorization server with a CIMD allowlist, DCR off and Google sign-in (ADR 0005,
  confirmed by spike 4a). Architecture: 11 invariants, 9 tables, 11 of 17 tools in increment 1 (17 of 20 since
  Phase 3, task 1),
  and the target estimator with its bounds.
- **Open assumptions:** the TDEE level, while 7,700 kcal/kg stays until data says otherwise;
  Fly.io's pricing staying near today's; whether Google requires app verification for the
  `openid email` scopes, checked at setup; Claude's client metadata URLs staying stable.
- **Needed from the user:** nothing blocking. Task 1 picks real days from the chat export, and
  the user confirms they are representative.

---

## Phase 2 — task breakdown

Each decision is an ADR in `docs/adr/`, made by the user from a short comparison (what it is, what
it replaces, trade-offs, monthly cost). `docs/02-architecture.md` assembles the result. Ordered so
each decision constrains the next.

| # | Decision | Inputs | Status |
|---|---|---|---|
| 1 | Backend language and framework | Task 4 spike (Python `mcp` 2.x works end to end); Android client later | ✅ ADR 0002, 2026-11-18: Python 3.13 on `mcp` 2.x; shared test vectors for offline arithmetic |
| 2 | Database and backup strategy | Single user; rule 3 (dump/restore); task 5 (volume vs managed) | ✅ ADR 0003, 2026-11-18: SQLite + Litestream to R2, restore tested in CI, portable SQL |
| 3 | Hosting, domain and off-site backup | Task 5; cost goal < 10 USD/month | ✅ ADR 0004, 2026-11-18: Fly.io, own subdomain, ~$4.70/month; Render as exit plan |
| 4 | Authorization server | Task 4 (in-process works; client behaviours listed) | ✅ ADR 0005, 2026-11-18: in process, CIMD allowlist with DCR off, Google sign-in for one account |
| 4a | **Spike: CIMD on the SDK's authorization server** (estimated 2–4 h). Done when Claude web and Claude Code both connect through CIMD with DCR disabled, an unlisted client ID is rejected, and the client document URLs of both surfaces are recorded | ADR 0005 item 2 | ✅ 2026-11-19: both surfaces connected, unlisted IDs refused, URLs in `docs/01-research.md`; `issuer` must equal `iss` exactly |
| 5 | Domain model and schema for increment 1 | Task 6 model and defects; task 8 rules (fat now required) | ✅ `docs/02-architecture.md` §2–3, 2026-11-18: 11 invariants, 9 tables |
| 6 | MCP tool surface for the diet increment | Current workflow (task 3); rule 1 invariants | ✅ §4: 17 tools designed, 11 in increment 1; revised to 20 and 17 on 2026-11-19 (Phase 3, tasks 1 and 2) |
| 7 | Target estimation: energy density and estimator | Task 8 measurement and open question 5 | ✅ §5: smoothed trend, 28-day window, 7,700 kcal/kg |

### Phase 1 gate summary (2026-11-18)

- **Decided:** remote MCP with in-process OAuth is viable; targets are computed in code before
  increment 1, within sourced bounds; the diet history imports as daily totals and the inventory
  is recounted at cutover; a personal domain is bought before the first deploy; cost goal
  < 10 USD/month.
- **Deferred on purpose:** task 2 (fallback food database: canonical-entry policy), task 7
  (before increment 2), task 9 (before increment 3).
- **Open assumptions:** the TDEE level (task 8) and Fly.io's pricing staying near today's.

---

## Phase 1 — re-scoped task breakdown

Findings live in `docs/01-research.md`; this table only tracks status.

| # | Task | Status |
|---|---|---|
| 1 | Local inference on the 6 GB VRAM ceiling | ✅ measured 2026-08-12; off the critical path since ADR 0001 |
| 2 | External food databases | 🔶 partial; demoted to fallback for foods outside the user's label-based catalog |
| 3 | Review of the current workflow (chat history and spreadsheets) | ✅ 2026-11-17 |
| 4 | **Remote MCP for the user's Claude client**: transport, authentication, limits, what a custom connector requires | ✅ 2026-11-17: spike passed end to end (web, mobile, refresh) with in-process OAuth on the Python SDK |
| 5 | **Hosting**: smallest always-on option that serves HTTPS and keeps the database in a backed-up volume; cost | ✅ researched 2026-11-18: Fly.io the cheapest fit (~$4/month), Render the fallback; needs a user-owned domain |
| 6 | **Import**: map the existing spreadsheets to a provisional domain model; list every integrity defect the import must handle | ✅ 2026-11-18: 18 defect classes; diet history imports as daily totals only, and inventory needs a recount at cutover |
| 7 | **Training progression**: documented rule sets for bodyweight and loaded progressions, with sources | ✅ researched 2026-12-11; rules adopted in ADR 0007 |
| 8 | **Targets**: energy expenditure, both a formula prior and an adaptive estimate from the user's weight trend and intake (the diet agent does this today), plus healthy bounds, with sources | ✅ researched 2026-11-18: smoothed-trend estimator about 3× steadier than the current method on the user's data; bounds with sources |
| 9 | Android 2026 for this project's scope, plus whether watch data is readable through Android's health data APIs | ✅ researched 2026-12-11: Kotlin, Compose, Room and an outbox; watch data through a spike on Garmin's Personal API, Health Connect as fallback |

Superseded: the extractor evaluation harness and the local-vs-API extraction spike. If a component
of this system later calls a model directly, they come back as tasks.

### Needed from the user

Nothing blocking. The domain is bought (2026-11-18, registered at Cloudflare with Cloudflare DNS);
the connector's subdomain is chosen at the first deploy and is permanent from then on, because it
is the OAuth resource. Cutover (Phase 4, increment 1) will need an inventory recount
and one review pass over the import normalization tables; see `docs/01-research.md`, task 6.

---

## Environment

Target development hardware: a GPU with **6 GB of VRAM**, with a measured usable budget of ~4.6 GiB
and thermal throttling under sustained load. Relevant only if local inference returns to the
critical path. See `docs/01-research.md`, task 1.
