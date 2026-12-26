"""Training loads made of parts (requirements §8.2, R8.1-R8.4).

The specification is the loads section of test_vectors/reference_training.py; this module passes
the `training_loads` suite. A load is never typed as kilograms: it names the parts worn or held,
and the kilograms are computed (I1).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import product
from typing import Literal

from health_planner.domain.errors import DomainError

KG_PER_LB = 0.45359237
WATCH_STEP_KG = 0.5  # ADR 0008 decision 5
LARGE_STEP = 0.10  # L4: past this share of what is moved, a step is large
P_MIN, P_MAX = 0.02, 0.10  # ADR 0007 decision 1
EPSILON = 1e-9

# Implement key -> labels of the parts used. An implement not used is absent.
Load = Mapping[str, Sequence[str]]


@dataclass(frozen=True)
class Part:
    label: str
    load: float  # in the implement's unit
    base: bool = False  # a configurable implement is never used without it


@dataclass(frozen=True)
class Implement:
    kind: Literal["fixed_set", "configurable"]
    unit: Literal["kg", "lb"]
    parts: tuple[Part, ...]


@dataclass(frozen=True)
class Slot:
    """An implement an exercise can carry, and how many of it: two dumbbells of a pair."""

    key: str
    implement: Implement
    count: int = 1


@dataclass(frozen=True)
class NextLoad:
    load: Load
    kg: float
    large: bool


@dataclass(frozen=True)
class _Option:
    kg: float
    labels: tuple[str, ...]


@dataclass(frozen=True)
class _Combination:
    kg: float
    options: tuple[_Option, ...]

    def load(self, slots: Sequence[Slot]) -> Load:
        return {s.key: list(o.labels) for s, o in zip(slots, self.options, strict=True) if o.labels}


def check_step(p: float) -> None:
    if not P_MIN <= p <= P_MAX:
        raise DomainError("out_of_range", "a load step is between 2% and 10%")


def watch_kg(kg: float) -> float:
    return math.floor(kg / WATCH_STEP_KG + 0.5) * WATCH_STEP_KG


def _picks(slot: Slot) -> list[_Option]:
    """Every way to use one slot: nothing, or parts that go together."""
    parts = slot.implement.parts
    picks: list[tuple[Part, ...]] = [()]
    if slot.implement.kind == "fixed_set":
        picks += [(part,) for part in parts]
    else:
        base = tuple(part for part in parts if part.base)
        extra = [part for part in parts if not part.base]
        for used in product((False, True), repeat=len(extra)):
            picks.append(base + tuple(x for x, u in zip(extra, used, strict=True) if u))
    factor = slot.count * (KG_PER_LB if slot.implement.unit == "lb" else 1.0)
    return [
        _Option(sum(x.load for x in pick) * factor, tuple(x.label for x in pick)) for pick in picks
    ]


def _options(slot: Slot) -> list[_Option]:
    """What one slot can carry, lightest first; equal weights keep the one with fewest parts."""
    kept: list[_Option] = []
    for o in sorted(_picks(slot), key=lambda o: (o.kg, len(o.labels))):
        if not kept or o.kg > kept[-1].kg + EPSILON:
            kept.append(o)
    return kept


def _worn(slots: Sequence[Slot], load: Load) -> list[float]:
    """Kilograms per slot, refusing an implement or a part the exercise does not have. Any parts
    that go together are fine, also when others weigh the same."""
    if set(load) - {s.key for s in slots}:
        raise DomainError("invalid_argument", "the exercise does not take that implement")
    worn = []
    for slot in slots:
        labels = sorted(load.get(slot.key, ()))
        match = next((o.kg for o in _picks(slot) if sorted(o.labels) == labels), None)
        if match is None:
            raise DomainError("invalid_argument", f"{slot.key} has no such load")
        worn.append(match)
    return worn


def total_kg(slots: Sequence[Slot], load: Load) -> float:
    return sum(_worn(slots, load))


def _combinations(slots: Sequence[Slot], bodyweight: bool) -> list[_Combination]:
    combos = [_Combination(sum(o.kg for o in c), c) for c in product(*(_options(s) for s in slots))]
    if not bodyweight:  # the implement is the whole load, so there is always one
        combos = [c for c in combos if c.kg > EPSILON]
    return sorted(combos, key=lambda c: (c.kg, sum(len(o.labels) for o in c.options)))


def next_load(
    slots: Sequence[Slot], bodyweight: bool, load: Load, p: float, body_kg: float | None = None
) -> NextLoad | None:
    """The next load up, or None at the top (R8.2, R8.3). No slot gets lighter on the way."""
    worn = _worn(slots, load)
    now = sum(worn)
    heavier = [
        c
        for c in _combinations(slots, bodyweight)
        if c.kg > now + EPSILON
        and all(o.kg >= w - EPSILON for o, w in zip(c.options, worn, strict=True))
    ]
    if not heavier:
        return None
    fits = [c.kg for c in heavier if c.kg <= now * (1 + p) + EPSILON]
    chosen_kg = max(fits, default=heavier[0].kg)
    chosen = next(c for c in heavier if abs(c.kg - chosen_kg) <= EPSILON)
    return NextLoad(
        chosen.load(slots), chosen.kg, is_large(now, chosen.kg, body_kg if bodyweight else None)
    )


def is_large(before_kg: float, after_kg: float, body_kg: float | None) -> bool:
    """Above 10% of what is moved: the load, plus the body when it is part of it (R8.3). With
    neither there is nothing to compare, so the step is not large."""
    moved = before_kg + (body_kg or 0.0)
    return moved > EPSILON and (after_kg - before_kg) / moved > LARGE_STEP + EPSILON


def all_loads(slots: Sequence[Slot], bodyweight: bool) -> list[NextLoad]:
    """Everything an exercise can carry, lightest first, one for each weight."""
    out: list[NextLoad] = []
    for c in _combinations(slots, bodyweight):
        if not out or c.kg > out[-1].kg + EPSILON:
            out.append(NextLoad(c.load(slots), c.kg, False))
    return out


def loads_shown_as(slots: Sequence[Slot], bodyweight: bool, shown_kg: float) -> list[Load]:
    """The loads the watch would show as this many kilograms: more than one is a question for the
    user, not a guess (R8.18)."""
    return [
        c.load(slots)
        for c in _combinations(slots, bodyweight)
        if abs(watch_kg(c.kg) - shown_kg) <= EPSILON
    ]


def lighter_load(slots: Sequence[Slot], bodyweight: bool, load: Load, share: float) -> Load:
    """The heaviest load at or under a share of this one; or the same load (R8.4)."""
    worn = _worn(slots, load)
    limit = sum(worn) * share
    lighter = [
        c
        for c in _combinations(slots, bodyweight)
        if c.kg <= limit + EPSILON
        and all(o.kg <= w + EPSILON for o, w in zip(c.options, worn, strict=True))
    ]
    if not lighter:
        return load
    top = max(c.kg for c in lighter)
    return next(c for c in lighter if abs(c.kg - top) <= EPSILON).load(slots)
