"""Whether an exercise or an easy run got better (requirements R9.57 and R9.58).

These are ways to compare a person with themselves some weeks before, not records: only the change
between two scores means something, never a score on its own.
"""

from collections.abc import Sequence

REPS_AT_ONE = 30  # Epley: a set of n repetitions stands for (1 + n / 30) times its load
SECONDS_A_REP = 3  # a convention, to read a hold on the same scale
SIDE = 2  # sessions averaged at each end: one alone may be a bad day
SAME = 0.02


def score(
    measure: str, values: Sequence[float], load_kg: float, bodyweight: bool, body_kg: float | None
) -> float | None:
    """What a session of an exercise was worth. The body counts always as much as it weighs today,
    so losing weight neither raises nor lowers it."""
    if not values or (bodyweight and body_kg is None):
        return None
    reps = sum(values) / len(values) / (SECONDS_A_REP if measure == "seconds" else 1)
    moved = load_kg + (body_kg or 0 if bodyweight else 0)
    return (moved or 1) * (1 + reps / REPS_AT_ONE)


def base(scores: Sequence[float]) -> float | None:
    """What a change is measured against, or None when there are too few to tell one."""
    return sum(scores[:SIDE]) / SIDE if len(scores) >= 2 * SIDE else None


def change(scores: Sequence[float]) -> float | None:
    """The last sessions against the first ones, as a share."""
    first = base(scores)
    return sum(scores[-SIDE:]) / SIDE / first - 1 if first else None


def same_effort_pace(pace_s: float, avg_hr: float, at_hr: float) -> float:
    """The pace of an easy run as if its mean heart rate had been `at_hr`. Inside the easy range
    speed goes about in proportion to it."""
    return pace_s * avg_hr / at_hr
