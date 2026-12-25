"""An invented training program and the sessions done with it. Nothing here is a real routine."""

from datetime import UTC, date, datetime
from typing import Any

import sqlalchemy as sa

from health_planner.service.program import ProgramIn, load_program

MONDAY = date(2027, 3, 1)
NOW = datetime(2027, 3, 1, 15, tzinfo=UTC)

PROGRAM: dict[str, Any] = {
    "implements": [
        {
            "name": "Vest",
            "kind": "configurable",
            "unit": "kg",
            "loads": [
                {"label": "shell", "load": 1.0, "base": True},
                {"label": "small pair", "load": 2.0},
                {"label": "large pair", "load": 5.0},
            ],
        },
        {
            "name": "Dumbbells",
            "kind": "fixed_set",
            "unit": "kg",
            "loads": [{"label": f"{x} kg", "load": x} for x in (4, 6, 8, 10)],
        },
        {"name": "Rings", "kind": "equipment"},
    ],
    "exercises": [
        {
            "name": "Ring row",
            "r_min": 8,
            "r_max": 10,
            "slots": [{"implement": "Vest"}],
            "equipment": ["Rings"],
            "regions": ["grip", "elbow_left", "elbow_right"],
        },
        {
            "name": "Feet-up row",
            "r_min": 6,
            "r_max": 10,
            "slots": [{"implement": "Vest"}],
            "equipment": ["Rings"],
            "regions": ["grip"],
        },
        {
            "name": "Split squat",
            "laterality": "unilateral",
            "r_min": 10,
            "r_max": 12,
            "working_sets": 2,
            "slots": [{"implement": "Dumbbells", "count": 2}],
            "regions": ["knee_left", "knee_right"],
        },
        {"name": "Diamond push-up", "r_min": 6, "r_max": 12, "working_sets": 2},
        {"name": "Push-up", "r_min": 6, "r_max": 12, "working_sets": 2},
        {"name": "Plank", "measure": "seconds", "r_min": 30, "r_max": 60, "working_sets": 2},
        {"name": "Side bend", "r_min": 10, "r_max": 15, "slots": [{"implement": "Dumbbells"}]},
    ],
    "ladders": [{"name": "Row", "rungs": ["Ring row", "Feet-up row"]}],
    "tracks": [
        {
            "name": "Row",
            "exercise": "Ring row",
            "rule": "ladder",
            "start_load": {"Vest": ["shell"]},
        },
        {"name": "Split squat", "exercise": "Split squat", "start_load": {"Dumbbells": ["6 kg"]}},
        {"name": "Diamond push-up", "exercise": "Diamond push-up"},
        {"name": "Push-up", "exercise": "Push-up"},
        {"name": "Plank", "exercise": "Plank"},
    ],
    "session_types": [
        {
            "name": "Full body",
            "weekdays": [0, 3],
            "items": [
                {"track": "Row", "station": "Rings", "note": "palms facing"},
                {"track": "Split squat"},
                {"track": "Diamond push-up", "set_type": "drop", "segment": 1},
                {"track": "Push-up", "set_type": "drop", "segment": 2},
                {"track": "Plank"},
            ],
        },
        {"name": "Core", "items": [{"track": "Plank"}]},
    ],
}


def seed(engine: sa.Engine) -> None:
    with engine.begin() as conn:
        load_program(conn, ProgramIn.model_validate(PROGRAM), MONDAY, NOW)
