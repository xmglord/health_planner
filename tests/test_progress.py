"""Strength and running over eight weeks (requirements R9.57 and R9.58)."""

from datetime import timedelta

import pytest
import sqlalchemy as sa

from health_planner.api import training as api
from health_planner.db import schema as t
from health_planner.domain import gains
from health_planner.service import training
from health_planner.service.program import read_program
from health_planner.service.progress import Progress, progress
from tests import phone_world as w


def test_only_a_change_means_something() -> None:
    before = gains.score("reps", [8, 8, 8], 20, False, None)
    more = gains.score("reps", [9, 9, 9], 20, False, None)
    heavier = gains.score("reps", [8, 8, 8], 22, False, None)
    assert before is not None
    assert more is not None
    assert heavier is not None
    assert more / before == pytest.approx(39 / 38)
    assert heavier / before == pytest.approx(1.1)
    # A vest of 5 kg on a body of 75 is not a load that doubles.
    light, vest = (gains.score("reps", [8], kg, True, 75) for kg in (0, 5))
    assert light is not None
    assert vest is not None
    assert vest / light == pytest.approx(80 / 75)
    assert gains.score("reps", [8], 0, True, None) is None  # no weigh-in to count the body with
    assert gains.score("seconds", [90], 10, False, None) == gains.score(
        "reps", [30], 10, False, None
    )


def test_a_change_needs_two_sessions_at_each_end() -> None:
    assert gains.change([10, 10, 12]) is None
    assert gains.change([10, 10, 11, 13]) == pytest.approx(0.2)


def look(engine: sa.Engine) -> Progress:
    with engine.connect() as conn:
        return progress(conn, read_program(conn, w.TODAY), w.TODAY)


def test_strength_by_exercise(engine: sa.Engine) -> None:
    w.seed(engine)
    before = look(engine).strength
    assert (before.change, before.weeks) == (None, [])  # a few sessions prove nothing

    with engine.begin() as conn:
        for ago, reps in ((40, 6), (33, 6), (26, 7), (12, 9)):
            day = w.TODAY - timedelta(ago)
            sets = [api.SetIn(value=reps) for _ in range(3)]
            log = api.ExerciseLog(exercise="Ring row", sets=sets)
            training.log_session(conn, day, [log], False, None, None, w.at(day, 19))
    found = look(engine).strength
    row = next(e for e in found.exercises if e.exercise == "Ring row")
    assert [s.day for s in row.sessions] == sorted(s.day for s in row.sessions)
    assert row.change is not None
    assert row.change > gains.SAME
    assert row.sessions[0].index == 100
    assert found.change == row.change
    # The last week says the same as the change.
    assert found.weeks[-1].index == pytest.approx(100 * (1 + row.change), abs=0.2)
    assert sum(g.per_week for g in found.sets) > 0

    # Less on purpose is not a loss.
    with engine.begin() as conn:
        conn.execute(
            sa.update(t.logged_set).where(t.logged_set.c.reps == 9).values(kind="override", reps=1)
        )
    again = next(e for e in look(engine).strength.exercises if e.exercise == "Ring row")
    assert len(again.sessions) == len(row.sessions) - 1


def test_runs_at_one_heart_rate(engine: sa.Engine) -> None:
    w.seed(engine)
    runs = look(engine).runs
    assert len(runs.weeks) == 8
    assert runs.weeks[-1].monday == w.TODAY - timedelta(w.TODAY.weekday())
    assert runs.longest_m == 6500
    assert runs.at_hr is not None
    assert [e.day for e in runs.easy] == sorted(e.day for e in runs.easy)
    # The same pace with a slower heart is better.
    assert gains.same_effort_pace(420, 120, 130) < gains.same_effort_pace(420, 130, 130) == 420


def test_nothing_stored_is_no_progress(engine: sa.Engine) -> None:
    w.seed(engine)
    with engine.begin() as conn:
        for table in (t.logged_set, t.run_log):
            conn.execute(sa.delete(table))
    empty = look(engine)
    assert (empty.strength.exercises, empty.strength.change, empty.runs.easy) == ([], None, [])
    assert (empty.runs.longest_m, empty.runs.under_share) == (None, None)
