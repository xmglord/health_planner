"""Planning the week from the phone, end to end (requirements R9.42-R9.45)."""

import json
import os
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx2
import pytest
import sqlalchemy as sa
from starlette.testclient import TestClient

from health_planner.db import schema as t
from tests import phone_world as w
from tests.fake_week import FixedHelper, _rule
from tests.test_auth import FakeWorld
from tests.test_phone_api import AUTH, PHONE, REDIRECT, SNAPSHOT, serve, token, write


@pytest.fixture
def products(engine: sa.Engine) -> dict[str, int]:
    return w.seed(engine)


@pytest.fixture
def helper() -> FixedHelper:
    return FixedHelper()


@pytest.fixture
def phone(engine: sa.Engine, products: dict[str, int], helper: FixedHelper) -> Iterator[TestClient]:
    world = FakeWorld()
    with serve(engine, world, AUTH, helper=helper) as c:
        c.headers["authorization"] = f"Bearer {token(c, world, PHONE, REDIRECT)}"
        yield c


def ask(c: TestClient, kind: str, **body: Any) -> httpx2.Response:
    return c.post(f"/api/v1/week/{kind}", json=body)


def days(n: int = 7, **out: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "day": (w.TODAY + timedelta(i)).isoformat(),
            "type": w.WEEK[(w.TODAY + timedelta(i)).weekday()],
            "out": out.get(f"d{i}", []),
        }
        for i in range(1, n + 1)
    ]


def test_a_week_is_proposed_and_nothing_is_written(phone: TestClient) -> None:
    before = phone.get(SNAPSHOT).headers["etag"]
    r = ask(phone, "propose", days=days(d2=["lunch"]))
    assert r.status_code == 200, r.text
    week = r.json()["days"]
    assert [d["day"] for d in week] == [d["day"] for d in days()]
    for d in week:
        meals = {m["meal"]: m for m in d["meals"]}
        assert ("snack" in meals) == (d["type"] != "rest")
        assert meals["breakfast"]["chosen"]["lines"][0]["name"] == "Egg"
    lunch = next(m for m in week[1]["meals"] if m["meal"] == "lunch")
    assert (lunch["out"], lunch["chosen"]) == (True, None)
    assert week[1]["free_kcal"] > 0
    assert phone.get(SNAPSHOT).headers["etag"] == before


def test_the_phones_own_calls(phone: TestClient) -> None:
    """The app is tested on these answers. UPDATE_CONTRACT=1 rewrites them after a change."""
    requests = json.loads((w.CONTRACT / "week_requests.json").read_text())
    answers = {}
    for request in requests:
        r = phone.post(f"/api/v1/week/{request['path']}", json=request["body"])
        assert r.status_code == 200, (request["path"], r.text)
        answers[request["path"]] = r.json()
    text = json.dumps(answers, indent=1, ensure_ascii=False) + "\n"
    path = w.CONTRACT / "week_responses.json"
    if os.environ.get("UPDATE_CONTRACT"):
        path.write_text(text)
    assert path.read_text() == text, "week_responses.json is stale"


def test_an_accepted_week_replaces_what_was_pending(phone: TestClient) -> None:
    week = ask(phone, "propose", days=days(2, d2=["dinner"])).json()["days"]
    accepted = [
        {
            "day": d["day"],
            "type": d["type"],
            "meals": [
                {
                    "meal": m["meal"],
                    "out": m["out"],
                    "lines": [
                        {
                            "product_id": x["product_id"],
                            "quantity": {"value": x["quantity"], "unit": x["unit"]},
                        }
                        for x in (m["chosen"] or {"lines": []})["lines"]
                    ],
                }
                for m in d["meals"]
            ],
        }
        for d in week
    ]
    for _ in range(2):  # a retry changes nothing
        r = write(phone, "save_week", days=accepted, out_text="Eating out")
        assert (r.status_code, r.json()["day"]) == (200, None), r.text
    saved = {d["day"]: d for d in phone.get(SNAPSHOT).json()["days"]}
    for d in accepted:
        plan = saved[d["day"]]["plan"]
        want = [(m["meal"], x["product_id"]) for m in d["meals"] for x in m["lines"]]
        assert sorted((p["meal"], p["product_id"]) for p in plan if p["product_id"]) == sorted(want)
        assert saved[d["day"]]["day_type"]["planned"] == d["type"]
        assert all(p["planned_time"] for p in plan if p["meal"] == "breakfast")
    (out,) = [p for p in saved[accepted[1]["day"]]["plan"] if p["placeholder_text"]]
    assert (out["meal"], out["placeholder_text"]) == ("dinner", "Eating out")


def test_only_the_days_ahead_are_planned(phone: TestClient) -> None:
    today = {"day": w.TODAY.isoformat(), "type": "rest"}
    late = {"day": (w.TODAY + timedelta(8)).isoformat(), "type": "rest"}
    for wrong in ([today], [late], [days(1)[0]] * 2):
        r = ask(phone, "propose", days=wrong)
        assert (r.status_code, r.json()["code"]) == (422, "invalid_argument")
    r = write(phone, "save_week", days=[today | {"meals": []}], out_text="Out")
    assert r.json()["code"] == "invalid_argument"


def test_a_note_becomes_rules_that_exist(
    phone: TestClient, helper: FixedHelper, products: dict[str, int], engine: sa.Engine
) -> None:
    note = "a burger one day, lunch out tomorrow"
    r = ask(phone, "note", text=note, days=days())
    assert r.status_code == 200, r.text
    kinds = {x["kind"]: x for x in r.json()["rules"]}
    assert kinds["want"]["product_ids"] == [products["burger"]]
    assert kinds["eat_out"]["days"] == [days()[0]["day"]]
    assert r.json()["not_understood"] == ["something light"]
    assert f"<note>\n{note}\n</note>" in helper.prompts[0]

    # A product, a day or a rule it made up does not reach the phone.
    helper.rules = [
        _rule("want", "sushi", product_ids=[9999]),
        _rule("eat_out", "someday", days=["2031-01-01"], meals=["lunch"]),
        _rule("avoid", "eggs", product_ids=[products["egg"], 9999], times=99),
    ]
    again = ask(phone, "note", text="x", days=days()).json()
    assert [(x["words"], x["product_ids"]) for x in again["rules"]] == [("eggs", [products["egg"]])]
    assert again["not_understood"] == ["something light", "sushi", "someday"]
    with engine.connect() as conn:
        calls = conn.execute(sa.select(t.model_call.c.purpose, t.model_call.c.cost_usd)).all()
    assert [c.purpose for c in calls] == ["week_note", "week_note"]
    assert all(c.cost_usd < 0.001 for c in calls)


def test_wishes_shape_the_week(phone: TestClient, products: dict[str, int]) -> None:
    r = ask(phone, "propose", days=days(3), avoid=[products["yogurt"]])
    foods = {x["name"] for d in r.json()["days"] for m in d["meals"] if m["chosen"]
             for x in m["chosen"]["lines"]}  # fmt: skip
    assert "Strawberry yogurt" not in foods


def test_ideas_name_foods_and_code_gives_the_amounts(
    phone: TestClient, helper: FixedHelper, products: dict[str, int]
) -> None:
    others = [products["egg"]]
    r = ask(phone, "idea", meal="lunch", kcal=700, others=others)
    assert r.status_code == 200, r.text
    options = r.json()["options"]
    assert options
    for o in options:
        assert products["egg"] not in [x["product_id"] for x in o["lines"]]
        assert o["kcal"] == pytest.approx(sum(x["kcal"] for x in o["lines"]))
    helper.meals = [[9999], [products["egg"]]]
    r = ask(phone, "idea", meal="lunch", kcal=700, others=others)
    assert (r.status_code, r.json()["code"]) == (503, "reader_unavailable")


def test_the_limit_of_the_month_covers_every_call(phone: TestClient, engine: sa.Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.insert(t.model_call).values(
                called_at=w.NOW, purpose="label", model="claude-haiku-5-5",
                input_tokens=1, output_tokens=1, cost_usd=5.0,
            )
        )  # fmt: skip
    for kind, body in (
        ("note", {"text": "x", "days": days(1)}),
        ("idea", {"meal": "lunch", "kcal": 500}),
    ):
        r = ask(phone, kind, **body)
        assert (r.status_code, r.json()["code"]) == (409, "budget_reached")
    assert ask(phone, "propose", days=days(1)).status_code == 200  # code needs no model


def test_the_rest_of_the_day_makes_up_for_what_was_left_out(phone: TestClient) -> None:
    day = w.TODAY.isoformat()
    view = next(d for d in phone.get(SNAPSHOT).json()["days"] if d["day"] == day)
    lunch = [p for p in view["plan"] if p["meal"] == "lunch"]
    assert ask(phone, "fill", day=day).json()["ways"] == []  # nothing else at home helps
    bought = {"value": 1, "unit": "package"}
    write(phone, "purchase", "key-buy-01", product_id=lunch[0]["product_id"], quantity=bought)
    r = write(phone, "change_meal", day=day, meal="lunch", removed=[lunch[0]["id"]])
    short = r.json()["day"]
    ends = short["totals"]["kcal"]["value"] + sum(
        p["nutrients"]["kcal"] for p in short["plan"] if p["status"] == "pending"
    )
    r = ask(phone, "fill", day=day)
    assert r.status_code == 200, r.text
    ways = r.json()["ways"]
    assert ways
    for way in ways:
        assert abs(2300 - way["kcal"]) < abs(2300 - ends)
        assert "breakfast" not in [m["meal"] for m in way["meals"]]  # eaten already
        assert any(m["changed"] for m in way["meals"])
    past = (w.TODAY - timedelta(1)).isoformat()
    assert ask(phone, "fill", day=past).json()["code"] == "invalid_argument"


def test_nobody_else_gets_in(phone: TestClient) -> None:
    phone.headers.pop("authorization")
    for kind in ("propose", "note", "idea", "fill"):
        assert ask(phone, kind).status_code == 401
