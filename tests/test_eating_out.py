"""Eating out (requirements R9.51-R9.55): the table, and what a model may say of a photo."""

import json
import os
import re
from collections.abc import Iterator
from typing import Any

import anthropic
import httpx2
import pytest
import sqlalchemy as sa
from starlette.testclient import TestClient

from health_planner.db import schema as t
from health_planner.service import dishes, eating_out, labels
from health_planner.service.eating_out import MenuAnswer, MenuDish, PlateAnswer
from health_planner.service.model_calls import Claude, Meter
from tests import phone_world as w
from tests.fake_dishes import USAGE, FixedDishes, seen
from tests.test_auth import FakeWorld
from tests.test_phone_api import AUTH, PHONE, REDIRECT, serve, token

PHOTO = labels.JPEG + b"not really a picture"
TABLE = dishes.dishes()
ALCOHOL = {
    "beer", "beer_light", "michelada", "caguama", "wine_red", "wine_white", "tequila", "spirit",
    "margarita", "paloma", "cuba", "gin_tonic", "mojito", "pina_colada", "sangria",
}  # fmt: skip


@pytest.fixture
def reader() -> FixedDishes:
    return FixedDishes()


@pytest.fixture
def phone(engine: sa.Engine, reader: FixedDishes) -> Iterator[TestClient]:
    w.seed(engine)
    world = FakeWorld()
    with serve(engine, world, AUTH, dish_reader=reader) as c:
        c.headers["authorization"] = f"Bearer {token(c, world, PHONE, REDIRECT)}"
        yield c


# The table ----------------------------------------------------------------------------------------


def listed_line(lines: list[str], key: str) -> str:
    return next(x for x in lines if x.startswith(f"{key} |"))


def test_a_small_taco_comes_on_two_tortillas() -> None:
    taco = TABLE["taco_pork"]
    assert taco.small_per_100 is not None
    small = taco.sizes[0] * taco.small_per_100.kcal / 100
    normal = taco.sizes[1] * taco.per_100.kcal / 100
    assert small < normal
    # More of it is tortilla.
    assert taco.small_per_100.carbs_g > taco.per_100.carbs_g


def test_the_table_is_the_list_worked_out() -> None:
    lines = [x for x in DISHES_TXT.splitlines() if x and x[0] != "#"]
    listed = {x.split("|")[0].strip(): [p.strip() for p in x.split("|")] for x in lines}
    assert len(lines) == len(listed) == len(TABLE)
    for key, d in TABLE.items():
        _, es, en, made, *_ = listed[key]
        assert (d.small_per_100 is not None) == ("| small:" in listed_line(lines, key))
        assert (d.es, d.en) == (es, en), "run scripts/build_dishes.py again"
        assert d.sizes[1] == pytest.approx(sum(map(float, re.findall(r":(\d+)", made))), abs=1)


DISHES_TXT = (dishes.DATA.parent / "dishes.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("key", sorted(TABLE))
def test_a_dish_is_possible(key: str) -> None:
    d, p = TABLE[key], TABLE[key].per_100
    small, normal, large = d.sizes
    assert 0 < small < normal < large
    assert p.protein_g + p.fat_g + p.carbs_g <= 100
    # Of alcohol the table's four figures do not say where the energy comes from.
    if key not in ALCOHOL:
        from_macros = 4 * p.protein_g + 4 * p.carbs_g + 9 * p.fat_g
        assert p.kcal == pytest.approx(from_macros, rel=0.12, abs=12)


# The readings -------------------------------------------------------------------------------------


def test_a_plate_is_named_and_never_measured(phone: TestClient, reader: FixedDishes) -> None:
    r = phone.post("/api/v1/read_plate", content=PHOTO, headers={"accept-language": "es-MX"})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "dishes": [
            {"dish": "taco_pork", "count": 3, "size": "normal"},
            {"dish": "guacamole", "count": 1, "size": "small"},
            {"dish": "beer", "count": 1, "size": "normal"},
        ],
        "unknown": ["white sauce, on the side"],
    }
    assert reader.languages == ["Spanish"]


def test_the_answers_the_app_is_tested_on(phone: TestClient) -> None:
    """UPDATE_CONTRACT=1 rewrites them after a change."""
    answers = {
        name: phone.post(f"/api/v1/read_{name}", content=PHOTO).json() for name in ("plate", "menu")
    }
    text = json.dumps(answers, indent=1, ensure_ascii=False) + "\n"
    path = w.CONTRACT / "eating_responses.json"
    if os.environ.get("UPDATE_CONTRACT"):
        path.write_text(text)
    assert path.read_text() == text, "eating_responses.json is stale"


def test_only_what_is_in_the_table_is_taken(phone: TestClient, reader: FixedDishes) -> None:
    reader.on_plate = PlateAnswer(
        is_food=True,
        dishes=[seen("taco_pork", 2), seen("taco_pork", 1), seen("dragon", 1), seen("beer", 0),
                seen("wing", 400)],
        unknown=[" "],
    )  # fmt: skip
    got = phone.post("/api/v1/read_plate", content=PHOTO).json()
    assert [(d["dish"], d["count"]) for d in got["dishes"]] == [("taco_pork", 3), ("wing", 30)]
    assert got["unknown"] == ["dragon"]


def test_a_dish_given_by_its_name_is_found(phone: TestClient, reader: FixedDishes) -> None:
    named = [seen("Cerveza"), seen("Beer", 2), seen("taco_pork")]
    reader.on_plate = PlateAnswer(is_food=True, dishes=named, unknown=[])
    got = phone.post("/api/v1/read_plate", content=PHOTO).json()
    assert [(d["dish"], d["count"]) for d in got["dishes"]] == [("beer", 3), ("taco_pork", 1)]
    assert got["unknown"] == []


def test_a_menu_keeps_what_is_printed(phone: TestClient, reader: FixedDishes) -> None:
    assert reader.on_menu is not None
    reader.on_menu.dishes.append(
        MenuDish(name="Dragon with rice", price=0, kcal=-1, made_of=[seen("dragon"), seen("rice")])
    )
    got = phone.post("/api/v1/read_menu", content=PHOTO).json()["dishes"]
    assert [(d["name"], d["price"], d["kcal"]) for d in got[:2]] == [
        ("Grilled chicken with salad", 165, None),
        ("Burger with fries", 189, 1050),
    ]
    # Rice alone would pass for the whole dish.
    assert got[-1] == {"name": "Dragon with rice", "price": None, "kcal": None, "made_of": []}


@pytest.mark.parametrize("path", ["read_plate", "read_menu"])
def test_what_cannot_be_read_says_so_and_is_paid(
    phone: TestClient, reader: FixedDishes, engine: sa.Engine, path: str
) -> None:
    reader.on_plate = PlateAnswer(is_food=False, dishes=[], unknown=[])
    reader.on_menu = MenuAnswer(is_menu=False, dishes=[])
    r = phone.post(f"/api/v1/{path}", content=PHOTO)
    assert (r.status_code, r.json()["code"]) == (422, "label_unreadable")
    assert phone.post(f"/api/v1/{path}", content=b"GIF89a").json()["code"] == "invalid_argument"
    stranger = phone.post(f"/api/v1/{path}", content=PHOTO, headers={"authorization": ""})
    assert stranger.status_code == 401
    with engine.connect() as conn:
        spent = conn.execute(sa.select(t.model_call.c.purpose, t.model_call.c.cost_usd)).all()
    assert [tuple(x) for x in spent] == [
        (path.removeprefix("read_"), pytest.approx(USAGE.cost_usd))
    ]


def test_without_a_model_nothing_is_read(engine: sa.Engine) -> None:
    unset = eating_out.EatingOut(None, Meter(engine, 5, w.TZ, lambda: w.NOW))
    with pytest.raises(Exception, match="not set up"):
        unset.plate(PHOTO, "English")


def test_the_model_is_given_the_list_and_no_figures() -> None:
    asked: list[Any] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        asked.append(json.loads(request.content))
        return httpx2.Response(500, json={"type": "error", "error": {"type": "x", "message": "x"}})

    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle))
    client = anthropic.Anthropic(api_key="test", http_client=http, max_retries=0)
    reads = eating_out.ClaudeDishReader(Claude("test", "claude-haiku-5-5", client))
    for read in (reads.plate, reads.menu):
        with pytest.raises(Exception, match="did not answer"):
            read(PHOTO, "Spanish")
        prompt = asked[-1]["messages"][0]["content"][1]["text"]
        assert "taco_pork: Pork taco / Taco de cerdo (pastor, carnitas), 77 g" in prompt
        assert "in Spanish" in prompt
        assert "kcal" not in prompt.split("<dishes>")[1]
