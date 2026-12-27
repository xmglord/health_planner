"""What to do today, by how one feels (requirement R9.62). An invented week."""

from collections.abc import Mapping, Sequence
from datetime import date, timedelta

import pytest

from health_planner.domain.today import Now, ill, tired, well

TODAY = date(2030, 3, 14)  # a Thursday
A, B = "strength:A", "strength:B"
USUAL = [A, "easy", B, "intervals", "long", "light:B"]


def now(
    done: Mapping[int, Sequence[str]],
    plan: Mapping[int, Sequence[str]] | None = None,
    limit: float | None = None,
    usual: Sequence[str] = USUAL,
) -> Now:
    """Days ago, and days ahead as negative."""
    return Now(
        TODAY,
        {TODAY - timedelta(k): v for k, v in done.items()},
        {TODAY - timedelta(k): v for k, v in (plan or {}).items()},
        usual,
        run_m=10000,
        limit_m=limit,
        next_m={"easy": 4000, "long": 6000, "intervals": 5000},
    )


@pytest.mark.parametrize(
    ("state", "sessions", "why"),
    [
        (now({1: [A]}, {0: ["easy"]}), ("easy",), "in_week"),
        # B was for Tuesday and nobody did it, although the easy run is older.
        (now({3: [A], 9: ["easy"], 8: [B]}, {2: [B]}), (B,), "missed"),
        (now({1: [A], 9: ["easy"], 5: [B], 6: ["intervals"], 7: ["long"]}), ("easy",), "since"),
        (now({1: [A], 2: ["easy"], 3: [B], 4: ["long"]}), ("intervals",), "never"),
        # After a week with little training, not the intervals it missed.
        (now({3: ["easy"], 8: [A]}, {1: ["intervals"]}, usual=["intervals", A]), (A,), "since"),
        # Not what was done yesterday, nor what comes tomorrow, nor a run before a hard one.
        (now({1: [A]}, {-1: ["intervals"]}, usual=[A, "easy", B]), (B,), "never"),
        (now({1: [A]}, {-1: [B]}, usual=[A, B]), (), "enough"),
        (now({1: ["easy"], 6: [A]}, usual=["intervals", A]), (A,), "since"),
        (now({1: [B], 6: [A]}, limit=12000, usual=["easy", A]), (A,), "since"),  # too many km
        (now({n: [A] for n in range(1, 6)}), (), "in_a_row"),
        (now({12: [A], 14: [B]}, usual=[A, B]), ("light:B",), "gap"),
    ],
)
def test_feeling_well(state: Now, sessions: tuple[str, ...], why: str) -> None:
    said = well(state)
    assert said.sessions == sessions
    assert said.reasons[0].why == why


def test_what_would_do_as_well_is_offered() -> None:
    said = well(now({1: [A], 9: ["easy"], 5: [B], 6: ["intervals"], 7: ["long"]}))
    assert said.others == ("long", "intervals")
    assert [r.days for r in said.reasons] == [9]


@pytest.mark.parametrize(
    ("state", "sessions", "others"),
    [
        (now({1: [A]}), ("easy",), ("light:B",)),
        (now({1: ["easy"], 3: [A], 2: [B]}), ("light:A",), ("easy",)),
        (now({2: [B]}, {0: [A], -1: ["long"]}), ("light:A",), ()),  # no run before the long one
        (now({1: ["easy"]}, {-1: ["long"]}, usual=["easy", "long"]), (), ()),
    ],
)
def test_feeling_tired(state: Now, sessions: tuple[str, ...], others: tuple[str, ...]) -> None:
    said = tired(state)
    assert (said.sessions, said.others) == (sessions, others)


def test_ill_is_rest_and_a_softer_day_after() -> None:
    said = ill(now({}, {0: [A], -1: ["intervals", "strength:B"]}))
    assert said.sessions == ()
    assert said.tomorrow == ("easy", "light:B")
    assert [(r.why, r.session) for r in said.reasons] == [("ill", None), ("softer", "intervals")]
    assert ill(now({}, {-1: ["easy"]})).tomorrow is None
