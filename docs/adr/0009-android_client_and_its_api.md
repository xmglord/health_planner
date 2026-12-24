# ADR 0009 — Android client and its API

**Status:** proposed, 2026-12-24. Built ahead of its increment at the user's request; to be reviewed
before the first deploy. It covers the architecture only: the screens are a prototype until the
user experience is planned with the user (requirements §9.6).

## Context

The user wants one app for what happens every day: see the plan, weigh in, confirm a meal, close
the day, look at the week. None of it needs a model. Conversation (a photo, a change of plan)
stays in Claude's own app, and how often it is needed is measured before any chat is embedded
(decided 2026-12-16). Rule 2 asks for all of it without a connection. Task 9 of
`docs/01-research.md` chose the stack. The diet backend is in production; training is not, so the
first version of the app is diet only.

## Decision

1. **A native client**, Kotlin and Jetpack Compose, minSdk 34 and targetSdk 37, in `android/`:
   `domain`, the shared rules in pure Kotlin (ADR 0002), and `app`. Room, WorkManager and the
   Ktor client, as task 9 found. Dependencies are wired by hand.
2. **Its own HTTP API, `/api/v1`, on the same application**, over the same services as the MCP
   tools. The tools follow what a model uses well and may merge or change with the evaluation; an
   installed app cannot follow that. The alternative, the app calling the MCP endpoint, needs no
   new surface but ties the two together.
   - `GET /snapshot` brings everything the app shows: two weeks back, the week ahead, the catalog,
     stock, the shopping list and the weight trend, with an `ETag`.
   - One `POST` per kind of write, with the tools' errors and idempotency, plus the moment it
     happened. A meal is confirmed only as the phone showed it; if the plan changed, `plan_changed`.
3. **Offline: a cached snapshot and an outbox.** A write is stored first and sent later, in order,
   with a key made on the phone, so a retry changes nothing. What is waiting is shown on top of
   the snapshot with totals from the shared rules, marked as not sent. The server is the record. A
   write it refuses steps aside, with its reason, until the user decides.
4. **The same authorization server** (ADR 0005). The app is one more allowlisted client, with its
   document built from the public URL, PKCE and an App Link redirect, which Android gives only to
   the app signed with the certificate in `assetlinks.json`. The API takes only this client's
   tokens. Without `ANDROID_CERT_SHA256` the client and the API do not exist. On the phone the
   tokens are encrypted with a Keystore key and never backed up.
5. **One contract, tested from both sides.** The server's tests write a sample snapshot and the
   app's tests read it. The app's tests write requests, the server applies them, and the app checks
   that its offline totals equal the server's answers (`android/contract`).
6. **Installed by hand** from an APK signed with the user's key. No Play Store.

## Consequences

- No added recurring cost.
- Two front doors to one set of services: a rule added to a service reaches both, but a new field
  the app needs is also a change to the snapshot and to the committed schema.
- An installed app is older than the server for a while. The server may add fields; removing or
  changing one needs `/api/v2`.
- A refresh answer lost on the way makes the next refresh a reuse, which revokes the sign-in
  (R5.5). The user signs in again and the outbox is kept. If it happens often, a short grace
  period is the fix, in its own decision.
- Losing the signing key means uninstalling and installing with a new one; the data is on the
  server.
- Google maintains most of the stack (Android, Compose, Room, WorkManager) and JetBrains the rest.
  There is no community alternative to the platform itself.
- The first deploy that turns this on opens a new way to health data, so it gets a security
  review first.
