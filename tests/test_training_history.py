"""The strength history of the watch (requirements §8.7), with an invented program."""

from datetime import date
from typing import Any

import pytest
import sqlalchemy as sa

from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.importer import training as history
from health_planner.service import training
from tests.training_world import NOW, seed

SQUAT = ("LUNGE", "DUMBBELL_BULGARIAN_SPLIT_SQUAT")
DIAMOND = ("PUSH_UP", "DIAMOND_PUSH_UP")


def watch_set(label: tuple[str, str | None], reps: int, kg: float = 0, s: float = 30) -> Any:
    return {
        "setType": "ACTIVE",
        "repetitionCount": reps,
        "weight": kg * 1000 or -1,
        "duration": s,
        "exercises": [{"category": label[0], "name": label[1], "probability": 100.0}],
    }


def activity(number: int, day: str, *sets: Any) -> dict[str, Any]:
    rest = {"setType": "REST", "duration": 60.0}
    return {
        "id": number,
        "started_at": f"{day} 18:00:00",
        "sets": {"exerciseSets": [x for s in sets for x in (s, rest)]},
    }


def run(engine: sa.Engine, days: list[Any], **answers: Any) -> history.HistoryPlan:
    with engine.connect() as conn:
        return history.plan(conn, days, history.Answers.model_validate(answers))


def write(engine: sa.Engine, p: history.HistoryPlan) -> tuple[int, int]:
    with engine.begin() as conn:
        return history.apply(conn, p, NOW)


@pytest.fixture
def world(engine: sa.Engine) -> sa.Engine:
    seed(engine)
    return engine


def test_an_exact_name_needs_no_answer_and_sides_alternate(world: sa.Engine) -> None:
    p = run(
        world,
        [activity(1, "2027-02-22", *[watch_set(SQUAT, n, 12) for n in (10, 9, 10, 8)])],
    )
    assert p.questions == 0
    assert [(d.number, d.side, d.value) for d in p.sessions[0].sets] == [
        (1, "left", 10),
        (1, "right", 9),
        (2, "left", 10),
        (2, "right", 8),
    ]
    assert p.sessions[0].sets[0].load == {"Dumbbells": ["6 kg"]}


def test_what_nobody_settled_is_a_question_and_stops_the_write(world: sa.Engine) -> None:
    row = ("ROW", "INVERTED_ROW")  # two rungs have this name
    p = run(
        world,
        [
            activity(
                1,
                "2027-02-22",
                watch_set(row, 8),
                watch_set(("CURL", "CURL"), 8),
                watch_set(SQUAT, 10, 13),  # no pair of dumbbells weighs it
                watch_set(DIAMOND, 0),
            )
        ],
    )
    assert len(p.sessions[0].questions) == 5  # and the side that is missing
    with pytest.raises(DomainError):
        write(world, p)


def test_answers_by_label_date_and_order(world: sa.Engine) -> None:
    days = [
        activity(1, "2027-02-01", watch_set(("CORE", None), 1, s=44)),
        activity(
            2,
            "2027-02-08",
            watch_set(("CORE", None), 1, s=44),
            *[watch_set(DIAMOND, n) for n in (8, 7, 8, 6)],
        ),
    ]
    p = run(
        world,
        days,
        names=[{"label": "CORE/None", "exercise": "Plank", "since": "2027-02-05"}],
        activities={
            "2": {
                "names": {"PUSH_UP/DIAMOND_PUSH_UP": ["Diamond push-up", "Push-up"]},
                "values": {"Plank": [40]},
            }
        },
    )
    before, after = p.sessions
    assert before.kept_only == {"CORE/None": 1}
    assert not before.sets
    assert [(d.variation.name, d.number, d.value) for d in after.sets] == [
        ("Plank", 1, 40),
        ("Diamond push-up", 1, 8),
        ("Push-up", 1, 7),
        ("Diamond push-up", 2, 8),
        ("Push-up", 2, 6),
    ]
    assert write(world, p) == (1, 5)
    with world.connect() as conn:
        assert conn.execute(sa.select(sa.func.count(t.garmin_snapshot.c.id))).scalar() == 2
        types = conn.execute(sa.select(t.logged_set.c.set_type).order_by(t.logged_set.c.id))
        assert types.scalars().all() == ["working", "drop", "drop", "drop", "drop"]


def test_one_offs_and_tests_do_not_move_the_next_session(world: sa.Engine) -> None:
    def day(number: int, when: str, reps: int, kg: float) -> Any:
        return activity(number, when, *[watch_set(SQUAT, reps, kg)] * 4)

    days = [
        day(1, "2027-02-15", 11, 12),
        day(2, "2027-02-18", 10, 8),
        activity(3, "2027-02-20", *[watch_set(DIAMOND, 30)] * 2),
    ]
    p = run(world, days, activities={"2": {"one_off": "tired"}, "3": {"max_test": True}})
    assert write(world, p) == (3, 10)
    assert write(world, p) == (0, 0)  # once each
    with world.connect() as conn:
        following = dict(training.next_of_every_track(conn, date(2027, 2, 25)))
        assert following["Split squat"].load == {"Dumbbells": ["6 kg"]}
        assert following["Split squat"].targets == (12, 12)
        assert "Diamond push-up" not in following
        text = history.report(conn, p, date(2027, 2, 25))
    assert "one-off: tired" in text
    assert "maximum test" in text


def test_a_day_can_say_which_load_it_was(world: sa.Engine) -> None:
    days = [activity(1, "2027-02-15", watch_set(SQUAT, 10, 5), watch_set(SQUAT, 10, 5))]
    said = {"1": {"loads": {"Split squat": {"Dumbbells": ["6 kg"]}}}}
    assert run(world, days).questions == 2
    p = run(world, days, activities=said)
    assert [d.load for d in p.sessions[0].sets] == [{"Dumbbells": ["6 kg"]}] * 2


def test_an_answer_that_does_not_fit_is_refused(world: sa.Engine) -> None:
    days = [activity(1, "2027-02-15", watch_set(SQUAT, 10, 12), watch_set(SQUAT, 10, 12))]
    heavy = {"Split squat": {"12": {"Dumbbells": ["10 kg"]}}}
    with pytest.raises(DomainError, match="does not show"):
        run(world, days, loads=heavy)
    with pytest.raises(DomainError, match="no activity"):
        run(world, days, activities={"9": {}})
    assert run(world, days, activities={"1": {"values": {"Split squat": [10]}}}).questions
