"""What to do today, by how one feels (requirement R9.62). Rules, so the reasons can be read.

A day has session codes, as the week has them: `strength:<type>`, `light:<type>` and the kinds of
run. What is suggested is never written: the user takes it or leaves it. The figures here are
conventions, not evidence.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

Why = Literal[
    "in_week",  # it is what the week has for today
    "missed",  # it was for `day`, and was not done
    "since",  # `days` since the last one
    "never",  # none on record
    "tomorrow",  # `session` is tomorrow, so today is kept clear of it
    "distance",  # what the week has run, against its limit
    "in_a_row",  # `days` of training one after another
    "gap",  # `days` without training
    "enough",  # nothing fits with yesterday and tomorrow
    "tired",
    "ill",
    "softer",  # `session` is tomorrow, and too much for the day after an illness
]

IN_A_ROW = 5
GAP_DAYS = 10
LITTLE = 3  # days trained of the last seven: with fewer, intervals and the long run go last
OTHERS = 2
HARD = ("intervals", "long")
RUNS = ("easy", "long", "intervals")


@dataclass(frozen=True)
class Reason:
    why: Why
    session: str | None = None
    days: int | None = None
    day: date | None = None


@dataclass(frozen=True)
class Suggestion:
    sessions: tuple[str, ...]  # empty is rest
    reasons: tuple[Reason, ...]
    others: tuple[str, ...] = ()
    tomorrow: tuple[str, ...] | None = None  # what tomorrow would change to


@dataclass(frozen=True)
class Now:
    today: date
    done: Mapping[date, Sequence[str]]  # a session of no known type is there as ""
    plan: Mapping[date, Sequence[str]]  # this week and tomorrow
    usual: Sequence[str]  # everything the usual week has, in its order
    run_m: float = 0.0  # this week
    limit_m: float | None = None
    next_m: Mapping[str, float] = field(default_factory=dict)  # of the next run of each kind

    def did(self, ago: int) -> tuple[str, ...]:
        return tuple(whole(c) for c in self.done.get(self.today - timedelta(ago), ()))

    @property
    def tomorrow(self) -> tuple[str, ...]:
        return tuple(self.plan.get(self.today + timedelta(1), ()))

    def last(self, code: str) -> date | None:
        """The last time before today."""
        days = [d for d, x in self.done.items() if d < self.today and code in map(whole, x)]
        return max(days, default=None)

    def missed(self, code: str) -> date | None:
        monday = self.today - timedelta(self.today.weekday())
        week = [monday + timedelta(i) for i in range(self.today.weekday())]
        if any(code in map(whole, self.done.get(d, ())) for d in week):
            return None
        return next((d for d in week if code in self.plan.get(d, ())), None)


def whole(code: str) -> str:
    """A light session is that session, for when it was last done."""
    return "strength:" + code.removeprefix("light:") if code.startswith("light:") else code


def light(code: str) -> str:
    return "light:" + code.removeprefix("strength:") if code.startswith("strength:") else code


def _fits(now: Now, code: str) -> bool:
    """With yesterday, with tomorrow and with the distance of the week."""
    ahead = [whole(c) for c in now.tomorrow]
    if code not in RUNS:
        return code not in now.did(1) and code not in ahead
    if any(c in HARD for c in ahead) or (code in HARD and any(c in RUNS for c in now.did(1))):
        return False
    return now.limit_m is None or now.run_m + now.next_m.get(code, 0.0) <= now.limit_m


def _due(now: Now) -> list[str]:
    """What fits today: first what this week missed, then what has gone longest without. After a
    week with little training, a hard run is not the way back."""
    little = sum(1 for ago in range(1, 8) if now.did(ago)) < LITTLE

    def order(code: str) -> tuple[bool, bool, int]:
        last = now.last(code)
        ago = -(now.today - last).days if last else -9999
        return little and code in HARD, now.missed(code) is None, ago

    codes = [c for c in dict.fromkeys(now.usual) if not c.startswith("light:")]
    return sorted((c for c in codes if _fits(now, c)), key=order)


def _why(now: Now, code: str) -> list[Reason]:
    out: list[Reason] = []
    missed, last = now.missed(code), now.last(code)
    if missed is not None:
        out.append(Reason("missed", code, day=missed))
    elif last is not None:
        out.append(Reason("since", code, days=(now.today - last).days, day=last))
    else:
        out.append(Reason("never", code))
    hard = next((c for c in now.tomorrow if c in HARD), None)
    if hard is not None and code not in RUNS:
        out.append(Reason("tomorrow", hard))
    if code in RUNS and now.limit_m is not None:
        out.append(Reason("distance"))
    return out


def _in_a_row(now: Now) -> int:
    n = 0
    while now.did(n + 1):
        n += 1
    return n


def _since_any(now: Now) -> int | None:
    days = [d for d, x in now.done.items() if x and d < now.today]
    return (now.today - max(days)).days if days else None


def well(now: Now) -> Suggestion:
    row, gap, due = _in_a_row(now), _since_any(now), _due(now)
    planned = tuple(now.plan.get(now.today, ()))
    if gap is not None and gap > GAP_DAYS:
        # Back after a while: the same, easier. An easy run already repeats the last one.
        first = next((c for c in (*planned, *due) if c not in HARD), None)
        if first is not None:
            return Suggestion((light(first),), (Reason("gap", days=gap),))
    if planned:
        return Suggestion(planned, (Reason("in_week"),))
    if row >= IN_A_ROW:
        return Suggestion((), (Reason("in_a_row", days=row),), tuple(due[:OTHERS]))
    if not due:
        return Suggestion((), (Reason("enough"),))
    return Suggestion((due[0],), tuple(_why(now, due[0])), tuple(due[1 : 1 + OTHERS]))


def tired(now: Now) -> Suggestion:
    """A light session, or an easy run when yesterday was strength. Never intervals."""
    planned = [whole(c) for c in now.plan.get(now.today, ())]
    lifts = [c for c in planned if c not in RUNS]
    lifts += [c for c in _due(now) if c not in RUNS and c not in lifts]
    easy = "easy" in now.usual and _fits(now, "easy")
    lifted = any(c not in RUNS for c in now.did(1))
    if easy and (lifted or not lifts):
        others = (light(lifts[0]),) if lifts else ()
        return Suggestion(("easy",), (Reason("tired"),), others)
    if lifts:
        return Suggestion((light(lifts[0]),), (Reason("tired"),), ("easy",) if easy else ())
    return Suggestion((), (Reason("enough"),))


def ill(now: Now) -> Suggestion:
    """Rest, and a softer day after it if the week has something for it."""
    softer = tuple(dict.fromkeys("easy" if c in RUNS else light(c) for c in now.tomorrow))
    if softer == now.tomorrow:
        return Suggestion((), (Reason("ill"),))
    first = next(c for c in now.tomorrow if c not in softer)
    return Suggestion((), (Reason("ill"), Reason("softer", first)), tomorrow=softer)
