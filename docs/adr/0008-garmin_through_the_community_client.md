# ADR 0008 — Garmin through the community client, from the backend

**Status:** accepted, 2026-12-16; amended 2026-12-24

## Context

Increment 2 logs strength sets on the watch, running a structured workout the backend planned,
and reads them back after the session (`docs/00-phase-plan.md`, decided 2026-12-14). Task 9 of
`docs/01-research.md` and its watch spikes established what is possible:

- Garmin offers an individual no official write path. The Personal tier of the Developer Program
  is read-only, and its JSON carries only per-activity totals; the sets are in the FIT file.
- python-garminconnect (cyberjunky, MIT, community) uploads and schedules structured workouts,
  reads an activity's sets and replaces them. It logs in with the account's password and MFA and
  keeps tokens. It is unofficial: the Developer Program agreement forbids reverse engineering
  and scraping clients and ends on a breach, repeated failed logins trigger blocks of 48 hours
  or more, and a Garmin change broke it in March 2026. The user accepted this risk on 2026-12-14.
- Spike 5 (2026-12-15 and 16) ran the client from a throwaway Fly app with tokens from their own
  local login. Both runs read an activity's sets, uploaded, scheduled, read back, unscheduled and
  deleted a workout, with no MFA, password prompt or HTTP 429. The second ran after the access
  token had expired, and the client refreshed it on Fly. The refresh token's lifetime was not
  measured.
- The labelling spikes fixed how a session has to be written for the watch to record it well
  (see decision 5).

## Decision

1. **One client for Garmin: python-garminconnect, pinned to an exact version** like every
   dependency (ADR 0006). A new version is adopted only after it has been out seven days and a
   run of the spike-5 steps passes against it. The Personal API is not used: the client reads
   the sets directly, and one authorization path is less to keep alive. This replaces the plan
   of 2026-12-11 to read through the Personal API.
2. **It runs inside the backend on Fly.** The tokens come from a login made for the backend
   alone, on a workstation, never a copy of another holder's. They are seeded once through a
   secret read from stdin, moved to a file on the volume (mode 0600) and the secret is removed.
   The backend never holds the Garmin password and never logs in: it only loads and refreshes
   tokens. Token contents are never logged; the access token's expiry is, with each call.
   Garmin is called only on the user's request from the chat (plan a session, read it back,
   relabel it); nothing polls, so every call has a reason and a 429 has few chances.
3. **When the tokens stop working, the backend stops calling.** A failed refresh or an HTTP 401
   or 429 turns into a tool error that names the fix (log in again locally and reseed), and the
   backend makes no further Garmin call until then. Nothing retries a login.
4. **Three paths, in order.**
   1. *Planned:* the backend builds the session from the ADR 0007 rules, uploads it as a
      structured workout and schedules it for its day. After the session it reads the
      activity's sets and stores them with their origin.
   2. *Relabelled:* when a session ran without the workout, the backend reads its sets, maps
      them to the planned exercises by order and count, and writes the names back. Sessions
      follow the planned order, so order is a safe key. When the counts match it writes; when
      they do not, it shows the mapping it proposes and writes only after the user confirms it
      in the chat. Either way it stores the sets it replaced first, because the write replaces
      all of them.
   3. *Manual:* the sets are logged from the chat.

   Sets are corrected on the watch during the session, so what syncs is final. A correction made
   later in Garmin Connect is rare: reading an activity again is then an explicit request, which
   shows the differences and replaces the stored sets.
5. **How a session is written for the watch.**
   - Each exercise maps to an exact Garmin name; with no exact match, to its generic category,
     with the variation in the step's note. Never the closest other exercise.
   - Loads on the watch are rounded to its 0.5 kg step; the exact load lives in the backend.
   - A unilateral exercise is two sets per round, one per side. An alternating one is one set
     with one side's repetitions. A drop set is one set per segment.
   - Rests are open and end on the lap button. A timed hold is a short timed transition, then
     the hold, which can be cut short on lap but not extended, then an open rest.
   - Exercises go in straight sets, all sets of one before the next; the user does no circuits
     or supersets.
   - Each step's description carries what the watch cannot: what makes up the load, pauses,
     tempo and setup. The user reads it during the session, so it is written for that.
   - Notes about a session that already happened go in the activity's description.
6. **Garmin is a mirror; the backend is the record.** What the progression rules read is the
   stored sets, never a live read from Garmin, so Garmin going away loses the convenience, not
   the history.

## Consequences

- No added recurring cost: the client runs in the existing machine. Its memory use on the
  512 MB machine was not measured; spike 5 ran on 256 MB.
- The tokens file is not in the Litestream replica, which covers the database only. Losing the
  volume means a new local login and reseed, a few minutes of the user's time.
- A Garmin change can break the planned and relabelled paths with no notice. The manual path
  keeps the record whole; the tool errors make the break visible on first use.
- Using the client could cost the Personal API key under the agreement; nothing here depends on
  that key.
- The exercise catalog of increment 2 carries, per exercise or variation, its Garmin category
  and name, and whether it is unilateral, alternating or timed.

## Amendment, 2026-12-24 (accepted)

**Relabelling always asks** (changes decision 4.2). When a session ran without its planned workout,
the backend shows the mapping and waits for the user's yes, even when the counts match. Equal
counts do not show that the same exercises were done: a manual relabel that inferred an exercise
from its count, time and load got it wrong. A session that ran its planned workout is still stored
without asking.
