# ADR 0007 — Training progression rules

**Status:** accepted, 2026-12-11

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
