# ADR 0010 — Reading nutrition labels with the Claude API

**Status:** accepted by the user on 2026-12-25: the approach, the model to start with and the
monthly limit. Amends ADR 0009, which kept every photo in Claude's own app.

## Context

The user wants to add something new from the app, such as sweets eaten once, by photographing its
label, instead of going to the chat. This is the first component of the system that calls a model,
so it costs per use: a Claude plan does not cover calls from an application of one's own. Rule 1
says a model never produces numbers, and I6 that a transcribed number does not reach the catalog
until the user confirms it. The goal for the whole system is under 10 USD a month.

## Decision

1. **The server calls the Claude API**, with Anthropic's official SDK. The key never reaches the
   phone. The phone sends the photo to `POST /api/v1/read_label` and gets back the fields of a form.
2. **The model only copies.** It answers which figures are printed and on which basis, with the
   shape enforced by a schema. Rescaling to 100, the weight of a piece and every total are code. A
   figure it did not see, or gave twice, stays empty.
3. **The user confirms by saving the form**, where every figure read is on screen and can be
   changed. Before that, the shared rule `label_check` refuses what no food can hold and points out
   an energy that the macros do not explain.
4. **Claude Haiku 5.5 to start.** A photo is up to about 4,800 tokens; with the instructions and
   the answer it costs under 0.001 USD at the prices of 2026-12-25 (0.10 and 0.50 USD per million).
   Claude Sonnet 5.6 would cost about 0.02 USD. `LABEL_MODEL` changes it, if real labels show that
   Haiku misreads them.
5. **A limit of 5 USD a month, kept by the server.** Each call's cost is recorded, also when it
   read nothing, and reading stops at `LABEL_MONTHLY_USD` until the next month. The same limit set
   in the Claude Console backs it up.
6. **The photo is not kept.** The server holds it only while it is read, and logs neither it nor
   what it said. The phone deletes it once it is read. Its place and time are removed before it is
   sent. Anthropic processes it under the terms of its API.

## Alternatives

- **Text recognition on the phone** (ML Kit, maintained by Google): free and offline, but it gives
  loose lines, and putting a nutrition table back together from them breaks with each layout.
- **A database by barcode** (Open Food Facts, a community project): no photo to read, but the
  products the user buys are not all there and the figures are whatever someone typed.
- **Staying in the chat**: no cost, and it is what the user asked to stop doing.

## Consequences

- **Cost:** about 0.03 USD a month for 30 photos, never over 5. It is prepaid credit, 5 USD at
  least. The price can change; the table in `labels.py` has to follow it, and a model without a
  price there is refused.
- Reading needs a connection. Without one the photo waits on the phone, and the form can always be
  filled by hand.
- The server depends on one more service, only for this. Without `ANTHROPIC_API_KEY` everything
  else works.
