# ADR 0001 — Domain backend exposed over MCP first, Android client second

**Status:** accepted, 2026-11-17
**Supersedes:** the Phase 0 decisions "Client: native Android" and "Inference: Ollama in development,
Haiku 4.5 in production behind a swappable `InferenceProvider`" as the starting point of the build.

## Context

Phase 0 assumed the project was missing an app and a free-text meal parser. Three months of the real
workflow (two Claude chat agents writing to Google Sheets) show a different problem:

- **Diet and training share one loop:** a plan exists, the user confirms it or reports what changed,
  and someone keeps the books. Diet logging is weights per planned product; training logging is
  "done as prescribed" per exercise plus watch data.
- **The bookkeeper today is the LLM, with a spreadsheet as its database.** Over 66 days the diet chat
  issued more than 550 spreadsheet writes. The LLM does the arithmetic, decrements inventory and
  maintains formulas. Measured consequences: durations stored in the wrong unit, text in numeric
  columns, a real zero indistinguishable from a missing value, notes shifted to the wrong rows.
  (Wording corrected 2026-11-18 from "a missing day stored as zero"; see `docs/01-research.md`,
  task 6, defect D4. The decision is unaffected.)
- **Training results never reach structured storage.** "Done as prescribed" lives only in the chat,
  so the strength log keeps highlights, not sets, and progression cannot be computed.
- **State lives in conversations.** Chats hit the platform's per-chat image limit and have to be
  migrated with a hand-written handoff prompt. The two agents coordinate through prompts the user
  copies between them.
- The conversational part already works and is valued by the user. The user's own product catalog,
  built from nutrition labels, already serves as the food database for most entries.

Available time is 5-10 h/week. The user is learning Android from near zero.

## Decision

1. Build a **domain backend** that owns the plan, the log and the catalog, and performs every
   calculation in code: totals, inventory, targets, training progression.
2. Expose it first as an **MCP server** that the user's existing Claude client connects to. The
   conversation stays where it is; the bookkeeping moves out of the LLM.
3. **Diet is the first vertical increment**, because it is the most mature flow and the heaviest
   spreadsheet writer. Training, with set-level logging and rule-based progression, is second.
4. A **native Android client** comes after, for offline set-by-set session logging and charts.
   Reading watch data through Android's health data APIs is a candidate, not yet verified.
5. The existing spreadsheets are imported, so history starts at the first logged day, not at the
   first day of the new system.

## Consequences

- Non-negotiable rule 1 extends to training: the progression of reps, load and variant is computed
  by rules over logged sets. The LLM interprets subjective feedback and explains, but does not
  produce the numbers.
- Offline-first applies to the Android client. The chat path requires connectivity by nature.
- The LLM that converses is the user's Claude client, not a model the backend calls. Local
  inference and the `InferenceProvider` abstraction are deferred until a component of this system
  actually calls a model. The Phase 1 Ollama measurements stay valid but are no longer on the
  critical path.
- A remote MCP server needs a public HTTPS endpoint and authentication. Hosting moves earlier than
  the original plan, which had placed it after the architecture phase.
- The system depends on a consumer chat product for its first interface. MCP being an open protocol
  limits the lock-in: the same server works with other MCP clients or the API.
- Estimates from photos of restaurant food remain LLM estimates. They are stored with an explicit
  source and confidence and never mixed silently with weighed, label-based entries.
- Medical-adjacent topics stay out of the product, per rule 4.
