# ADR 0007 — Training progression rules

**Status:** accepted, 2026-12-11; amended 2026-12-16 and 2026-12-24

## Context

Rule 1 covers training as it covers diet: the next session's load, repetitions or variation come
from rules in code, never from the model. Task 7 of `docs/01-research.md` (2026-12-11) collected
the rule sets with their sources. The evidence fixes the shape of a progression: progress
repetitions within a range, then load or variation; bound each step; cut volume on a stall. It
leaves almost every threshold to coaching convention. Increment 2 needs the rules before its
schema.

## Decision

The rule sets of task 7 are adopted as written; the ids below are the research table's.

1. **Loaded exercises (L1, L2, L4).** Double progression in a rep range `[r_min, r_max]`: when
   every working set reaches `r_max`, the load rises by `p` (2–10%, per exercise), rounded down to
   the implement's step; otherwise the load holds and a repetition is added where a set fell
   short. When the implement's next step is above 10% of the load, progress is by repetitions
   only, and after the jump the range restarts at `r_min`. The model stores the available loads
   per implement, in its own unit.
2. **Bodyweight exercises (B1–B4).** An ordered ladder of variations, each with its rep range:
   advance after 2 consecutive sessions with every working set at `r_max`, starting the next at
   `r_min`; revert if it falls short of `r_min − 2`; step back after 2 consecutive sessions under
   `r_min`. Added weight follows decision 1 once the bodyweight version reaches `r_max`.
   Assistance bands are an ordinal, never kilograms. Timed holds treat seconds as repetitions;
   tempo is part of the variation.
3. **RIR (L3) is logged per set and does not steer the load.** The adjustment of Helms et al.
   (±2% per 0.5 RPE outside the target, at RIR ≤ 4 and at most ±5% per session) is enabled later,
   in its own decision, once the logged sets show whether the estimates are consistent.
4. **Stall and deload (S1–S3).** A stall is no progress in the exercise's key measure across 3
   consecutive exposures; it triggers one week at half the sets, the same exercises and 10% less
   load, after which training resumes from the values before it. No deload is scheduled.
5. **Set types.** Drop sets and max tests are their own set types, logged and excluded from the
   progression measure.
6. **Running (R1).** No session longer than 1.10 × the longest run of the last 30 days.
7. **Climbing and flexibility** are logged without a progression rule.
8. **Parameters live with the prescription.** Every threshold above is a per-exercise parameter
   stored with each prescription, so a past recommendation stays reproducible when a parameter
   changes, as target sets do for diet.

## Consequences

- The bounds of rule 4 hold by construction: no load step above 10%, no run above 1.10 × the
  30-day longest, and a stall always lowers volume.
- Each rule is arithmetic over logged sets and gets shared test vectors (ADR 0002), so the
  Android client can compute the next session offline.
- The schema of increment 2 needs, per set: exercise or variation, set type, load, repetitions
  or seconds, and RIR; per implement, its available loads.
- Thresholds are convention, not evidence; changing one is a new parameter value, not a new ADR.

## Amendment, 2026-12-16 (accepted)

Task 4a of increment 2. The architecture review (`docs/02-architecture.md` §7.8) found two gaps.

1. **Running** (replaces decision 6). Runs are planned, not only capped, by the rules R1–R8 of
   task 7's running section: intensities in bpm from the user's heart-rate zones, at most two runs
   a week above zone 2, easy runs progressing by duration, the long run by distance under the
   1.10 × cap, intervals as 4 × 4 progressing by repeats, no week more than 30% above the one
   before, and stop criteria as numbers. Every threshold is a per-run-type parameter stored with
   the prescription (decision 8).
   Intervals keep the source's intensity and recovery (90–95% of HRmax, 3 min of active
   recovery at about 70%) rather than a lighter variant: decided by the user on 2026-12-16, on the
   standing rule that a recommendation with evidence wins over the current habit.
2. **Drop sets** (changes decision 5). Mechanical drop sets are the user's main overload tool, so
   each segment progresses by its own repetitions under decisions 1 and 2, as if it were its own
   exercise in the same session. Max tests stay out of the progression measure.

## Amendment, 2026-12-24 (accepted)

Writing the rules as code (`docs/03-requirements.md` §8) left four cases open. Decided by the user;
all four are convention, not evidence.

1. **Large load steps** (completes decision 1). A step above 10% is taken once every working set
   reaches 2 repetitions over `r_max`, or two 5-second steps over in a hold, and the range restarts
   at `r_min`. If the first session at the new load averages more than 2 under `r_min`, the load
   goes back. "No load step above 10%" in the consequences becomes: none above 10% without that
   margin and that way back.
2. **What the 10% is measured against** (changes decision 2). On a bodyweight exercise, against the
   body plus the added load, because that is what moves; the added load alone made almost every
   step of a vest a large one. The choice of the next load does not change: it still rises one
   available step at a time. Without a recent body weight the added load alone is used, which is
   stricter.
3. **Falling short** (decision 2) is judged on the mean of the working sets, so one bad last set
   does not undo a variation.
4. **A deload** (decision 4) covers the exercise that stalled, not the whole week.
