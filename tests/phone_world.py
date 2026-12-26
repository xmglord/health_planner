"""An invented fortnight for the phone: the snapshot the app is built and tested against.

Everything goes through the services, as real use does. Dates, ids and values are fixed, so the
snapshot is the same on every run and can be committed (requirements R9.3).
"""

from copy import deepcopy
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from health_planner.api import models
from health_planner.api import training as training_api
from health_planner.config import Settings
from health_planner.db import schema as t
from health_planner.service import body, intake, inventory, plan, training
from health_planner.service.program import ProgramIn, load_program
from tests.test_get_day import insert, seed_catalog
from tests.training_world import PROGRAM

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "android" / "contract"

TZ = ZoneInfo("America/Mexico_City")
TODAY = date(2030, 3, 13)  # a Wednesday
NOW = datetime(2030, 3, 13, 20, 15, tzinfo=UTC)  # 14:15 in the user's zone
SETTINGS = Settings(database_url="unused", time_zone=TZ, day_cutoff=time(4), training_tools=True)
POLICY = intake.Policy()
TARGETS = {
    "rest": (2000.0, 120.0, 150.0, 45.0),
    "strength": (2300.0, 120.0, 150.0, 50.0),
    "cardio": (2200.0, 120.0, 150.0, 50.0),
    "strength_cardio": (2400.0, 120.0, 150.0, 55.0),
}
WEEK: list[models.DayTypeName] = [
    "strength",
    "strength_cardio",
    "strength",
    "cardio",
    "rest",
    "strength_cardio",
    "rest",
]


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), TZ).astimezone(UTC)


def line(
    meal: models.Meal, pid: int, value: float, unit: models.Unit, hour: int
) -> models.PlanLineIn:
    return models.PlannedProduct(
        meal=meal,
        product_id=pid,
        quantity=models.QuantityIn(value=value, unit=unit),
        planned_time=time(hour),
    )


def menu(p: dict[str, int]) -> list[models.PlanLineIn]:
    return [
        line("breakfast", p["egg"], 180, "g", 8),
        line("breakfast", p["linseed_bread"], 70, "g", 8),
        line("lunch", p["burger"], 230, "g", 14),
        line("lunch", p["bun"], 120, "g", 14),
        line("lunch", p["monterey"], 30, "g", 14),
        line("dinner", p["shake"], 1, "piece", 21),
        line("dinner", p["yogurt"], 150, "g", 21),
    ]


def weighed(pid: int, grams: float) -> models.ItemIn:
    return models.ProductItemIn(
        product_id=pid, quantity=models.QuantityIn(value=grams, unit="g"), provenance="weighed"
    )


def seed(engine: sa.Engine) -> dict[str, int]:
    """Fourteen closed days, today half eaten, and the week ahead planned."""
    with engine.begin() as conn:
        products = seed_catalog(conn)
        target_set = insert(
            conn, sa.insert(t.target_set).values(effective_from=date(2030, 1, 1), method="manual")
        )
        for day_type, (kcal, protein, protein_max, fat) in TARGETS.items():
            conn.execute(
                sa.insert(t.target_by_day_type).values(
                    target_set_id=target_set,
                    day_type=day_type,
                    kcal=kcal,
                    protein_g=protein,
                    protein_g_max=protein_max,
                    fat_g_min=fat,
                )
            )
        # Enough for the fortnight; bread, burgers and shakes run short for the week ahead.
        purchases: tuple[tuple[str, float, models.Unit], ...] = (
            ("egg", 3, "package"),
            ("linseed_bread", 2, "package"),
            ("burger", 5, "package"),
            ("bun", 5, "package"),
            ("monterey", 2, "package"),
            ("yogurt", 4, "package"),
            ("shake", 20, "piece"),
        )
        for key, value, unit in purchases:
            inventory.record_purchase(
                conn,
                products[key],
                models.QuantityIn(value=value, unit=unit),
                None,
                at(TODAY, 7),
            )
        for i in range(-14, 8):
            day = TODAY + timedelta(i)
            plan.save_plan(
                conn,
                day,
                menu(products),
                None,
                WEEK[day.weekday()],
                at(day - timedelta(1), 22),
            )
            if i > 0:
                continue
            if i != -5:  # a day without a weigh-in
                wave = (0.3, -0.2, 0.1, -0.3, 0.2)[i % 5]
                body.log_body_measurement(
                    conn, day, at(day, 7), round(64.0 - 0.06 * (i + 14) + wave, 1),
                    21.0, 38.0, 6.0, "morning, after waking",
                )  # fmt: skip
            _eat(conn, day, "breakfast", 1 + (i % 3) * 0.05)
            if i == 0:
                continue
            _eat(conn, day, "lunch", 1 + (i % 4) * 0.04)
            _eat(conn, day, "dinner", 1.0)
            if i % 4 == 0:
                intake.log_intake(
                    conn, day, "snack",
                    [models.FreeItemIn(
                        name="Tacos at the market",
                        quantity=models.QuantityIn(value=250, unit="g"),
                        nutrients=models.CoreNutrients(
                            kcal=520, protein_g=24, fat_g=22, carbs_g=55
                        ),
                        provenance="estimated_description",
                        confidence=0.7,
                    )],
                    False, POLICY, at(day, 18),
                )  # fmt: skip
            body.update_day(conn, day, None, WEEK[day.weekday()], None, True, None, at(day, 23))
    _train(engine)
    return products


def _eat(conn: sa.Connection, day: date, meal: models.Meal, factor: float) -> None:
    lines = [x for x in plan.pending_lines(conn, day, meal) if x.product_id is not None]
    plan.confirm_planned(
        conn, day, meal,
        [
            models.Adjustment(
                plan_item_id=x.id,
                quantity=models.QuantityIn(value=round(x.quantity * factor), unit="g"),
            )
            for x in lines
            if x.unit == "g"
        ],
        POLICY, at(day, {"breakfast": 8, "lunch": 14, "dinner": 21}[meal], 30),
    )  # fmt: skip


def _train(engine: sa.Engine) -> None:
    """Strength today, and the same session done a week ago."""
    program = deepcopy(PROGRAM)
    program["session_types"][0]["weekdays"] = [TODAY.weekday()]
    before = TODAY - timedelta(7)

    def did(exercise: str, values: list[float], **load: list[str]) -> training_api.ExerciseLog:
        sets = [training_api.SetIn(value=v, rir=2) for v in values]
        return training_api.ExerciseLog(exercise=exercise, sets=sets, load=load or None)

    with engine.begin() as conn:
        load_program(conn, ProgramIn.model_validate(program), TODAY, at(before, 8))
        training.log_session(
            conn,
            before,
            [
                did("Ring row", [8, 8, 7], Vest=["shell"]),
                did("Split squat", [12, 12], Dumbbells=["6 kg"]),
                did("Diamond push-up", [6, 6]),
                did("Push-up", [6, 6]),
                did("Plank", [40, 35]),
            ],
            False,
            None,
            None,
            at(before, 19),
        )
