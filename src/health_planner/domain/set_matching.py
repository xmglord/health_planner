"""Sets read from the watch against the planned ones (requirements §8.5, R8.16-R8.18; T5).

The specification is `match_sets` in test_vectors/reference_training.py; this module passes the
`training_matching` suite. Nothing is written from here: with unequal counts the result is a
proposal the user has to confirm (ADR 0008 decision 4).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from health_planner.domain.loads import EPSILON, watch_kg

GAP = 1.5
NO_NAME = 1.0
WRONG_NAME = 3.5  # more than two gaps, so a proposal never pairs across names

Change = Literal["value", "load"]


@dataclass(frozen=True)
class PlannedSet:
    id: str
    exercise: str
    measure: Literal["reps", "seconds"]
    target: float
    load_kg: float = 0.0
    setup_offset_s: float = 0.0


@dataclass(frozen=True)
class ReadSet:
    index: int
    exercise: str | None  # a name given by a person or a planned workout, never a watch guess
    reps: float | None
    seconds: float | None
    weight_kg: float = 0.0

    def measured(self, p: PlannedSet) -> float | None:
        return self.seconds if p.measure == "seconds" else self.reps


@dataclass(frozen=True)
class Pair:
    planned: str
    read: int
    value: float | None
    load_kg: float
    load_precision: Literal["exact", "watch_rounded"]
    changed: tuple[Change, ...]
    name_conflict: bool


@dataclass(frozen=True)
class Matching:
    counts_match: bool
    pairs: tuple[Pair, ...]
    missing: tuple[str, ...]
    extra: tuple[int, ...]


def match_sets(planned: Sequence[PlannedSet], read: Sequence[ReadSet]) -> Matching:
    if len(planned) == len(read):
        return Matching(
            True, tuple(_pair(p, r) for p, r in zip(planned, read, strict=True)), (), ()
        )
    return _align(planned, read)


def _pair(p: PlannedSet, r: ReadSet) -> Pair:
    value = r.measured(p)
    if p.measure == "seconds" and value is not None:
        value = max(0.0, value - p.setup_offset_s)
    exact = abs(watch_kg(p.load_kg) - r.weight_kg) <= EPSILON
    changed: list[Change] = []
    if value != p.target:
        changed.append("value")
    if not exact:
        changed.append("load")
    return Pair(
        planned=p.id,
        read=r.index,
        value=value,
        load_kg=p.load_kg if exact else r.weight_kg,
        load_precision="exact" if exact else "watch_rounded",
        changed=tuple(changed),
        name_conflict=r.exercise is not None and r.exercise != p.exercise,
    )


def _cost(p: PlannedSet, r: ReadSet) -> float:
    name = NO_NAME if r.exercise is None else 0.0 if r.exercise == p.exercise else WRONG_NAME
    value = r.measured(p)
    return name + (1.0 if value is None else min(1.0, abs(value - p.target) / p.target))


def _align(planned: Sequence[PlannedSet], read: Sequence[ReadSet]) -> Matching:
    """The cheapest pairing that keeps both orders (sequence alignment with a fixed gap cost)."""
    n, m = len(planned), len(read)
    rest = [[(n - a + m - b) * GAP for b in range(m + 1)] for a in range(n + 1)]
    for a in reversed(range(n)):
        for b in reversed(range(m)):
            rest[a][b] = min(
                _cost(planned[a], read[b]) + rest[a + 1][b + 1],
                rest[a + 1][b] + GAP,
                rest[a][b + 1] + GAP,
            )
    pairs: list[Pair] = []
    missing: list[str] = []
    extra: list[int] = []
    a = b = 0
    while a < n and b < m:
        paired = _cost(planned[a], read[b]) + rest[a + 1][b + 1]
        if abs(rest[a][b] - paired) <= EPSILON:
            pairs.append(_pair(planned[a], read[b]))
            a, b = a + 1, b + 1
        elif abs(rest[a][b] - rest[a + 1][b] - GAP) <= EPSILON:
            missing.append(planned[a].id)
            a += 1
        else:
            extra.append(read[b].index)
            b += 1
    missing += [p.id for p in planned[a:]]
    extra += [r.index for r in read[b:]]
    return Matching(False, tuple(pairs), tuple(missing), tuple(extra))
