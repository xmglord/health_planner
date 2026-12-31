"""The user's rules of the diet plan, from the phone to the week they shape (R9.68)."""

# ruff: noqa: F401, F811 - the fixtures come from the tests of the week

from datetime import timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from starlette.testclient import TestClient

from health_planner.db import schema as t
from health_planner.service.week_ideas import RuleAnswer
from tests import phone_world as w
from tests.fake_week import FixedHelper
from tests.test_phone_api import SNAPSHOT, write
from tests.test_week import ask, days, helper, phone, products


def rule(kind: str, words: str, *ids: int, **more: Any) -> dict[str, Any]:
    return {"kind": kind, "words": words, "product_ids": list(ids)} | more


def rules(c: TestClient) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = c.get(SNAPSHOT).json()["rules"]
    return found


def keep(c: TestClient, key: str, r: dict[str, Any]) -> Any:
    return write(c, "save_rule", key, rule=r)


def foods(c: TestClient, n: int = 7, **more: Any) -> list[tuple[str, str, set[int]]]:
    r = ask(c, "propose", days=days(n), **more)
    assert r.status_code == 200, r.text
    return [
        (d["day"], m["meal"], {x["product_id"] for x in m["chosen"]["lines"]})
        for d in r.json()["days"]
        for m in d["meals"]
        if m["chosen"]
    ]


def test_a_rule_is_kept_switched_off_and_removed(
    phone: TestClient,
    products: dict[str, int],
) -> None:
    before = len(rules(phone))
    r = keep(phone, "rule-key-1", rule("unused", "Yogurt", products["yogurt"]))
    assert (r.status_code, r.json()["day"]) == (200, None), r.text
    mine = rules(phone)[-1]
    assert (mine["kind"], mine["words"], mine["enabled"]) == ("unused", "Yogurt", True)
    assert not any(products["yogurt"] in f for _, _, f in foods(phone))
    write(phone, "change_rule", "rule-key-2", rule_id=mine["id"], enabled=False)
    assert rules(phone)[-1]["enabled"] is False
    assert any(products["yogurt"] in f for _, _, f in foods(phone))
    write(phone, "change_rule", "rule-key-3", rule_id=mine["id"], remove=True)
    assert len(rules(phone)) == before
    gone = write(phone, "change_rule", "rule-key-4", rule_id=mine["id"], enabled=True)
    assert gone.json()["code"] == "not_found"


def test_the_last_word_on_a_food_counts(
    phone: TestClient,
    products: dict[str, int],
) -> None:
    egg, yogurt = products["egg"], products["yogurt"]
    keep(phone, "rule-key-1", rule("unused", "Egg and yogurt", egg, yogurt))
    keep(phone, "rule-key-2", rule("home", "Yogurt", yogurt))
    uses = {(x["kind"], *x["product_ids"]) for x in rules(phone) if x["kind"] in ("unused", "home")}
    assert uses == {("unused", egg), ("home", yogurt)}
    for key in ("rule-key-3", "rule-key-4"):  # said twice, kept once
        keep(phone, key, rule("apart", "Egg", egg, with_words="yogurt", with_ids=[yogurt]))
    assert sum(x["kind"] == "apart" for x in rules(phone)) == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "needs", "words": "Bun", "product_ids": [1]},
        {"kind": "apart", "words": "Bun", "product_ids": [1], "with_ids": [1]},
        {"kind": "same", "words": "Bread", "product_ids": [1]},
        {"kind": "unused", "words": "Nothing"},
        {"kind": "eat_out", "words": "", "weekdays": [7], "meals": ["lunch"]},
        {"kind": "unused", "words": "Ghost", "product_ids": [9999]},
    ],
)
def test_half_a_rule_is_refused(phone: TestClient, bad: dict[str, Any]) -> None:
    assert keep(phone, "rule-key-1", bad).status_code in (404, 422)


def test_used_only_while_there_is_some(
    phone: TestClient,
    products: dict[str, int],
) -> None:
    """Shakes are bought for a week of them; with the rule, only the ones at home are planned."""
    shake = products["shake"]
    write(phone, "recount", "rule-key-0", product_id=shake, counted={"value": 2, "unit": "piece"})
    assert sum(shake in f for _, _, f in foods(phone)) > 2
    keep(phone, "rule-key-1", rule("home", "Shake", shake))
    assert sum(shake in f for _, _, f in foods(phone)) <= 2


def test_how_often_counts_the_days_already_planned(
    phone: TestClient,
    products: dict[str, int],
) -> None:
    burger = products["burger"]
    keep(phone, "rule-key-1", rule("at_most", "Burger", burger, times=2))
    week = foods(phone)
    assert len({d for d, _, f in week if burger in f}) <= 2
    # A single day planned again: the rest of the week has it six times already.
    assert not any(burger in f for _, _, f in foods(phone, 1))


def test_the_bread_at_home_takes_the_place_of_the_other(
    phone: TestClient,
    products: dict[str, int],
    engine: sa.Engine,
) -> None:
    linseed, bun = products["linseed_bread"], products["bun"]
    write(phone, "stock_out", "rule-key-0", product_id=linseed, reason="waste")
    bought = {"value": 9, "unit": "package"}
    write(phone, "purchase", "rule-key-1", product_id=bun, quantity=bought)
    with engine.begin() as conn:
        conn.execute(sa.update(t.diet_rule).values(enabled=False))  # the bun goes with anything
    breakfasts = [f for _, m, f in foods(phone) if m == "breakfast"]
    assert any(linseed in f for f in breakfasts)
    keep(phone, "rule-key-2", rule("same", "Linseed bread and bun", linseed, bun))
    breakfasts = [f for _, m, f in foods(phone) if m == "breakfast"]
    assert not any(linseed in f for f in breakfasts)
    assert any(bun in f for f in breakfasts)


def test_words_become_a_rule_the_user_can_keep(
    phone: TestClient,
    helper: FixedHelper,
    products: dict[str, int],
) -> None:
    before = rules(phone)
    r = ask(phone, "rule", text="the bun only goes with a burger")
    assert r.status_code == 200, r.text
    (said,) = r.json()["rules"]
    assert (said["kind"], said["product_ids"]) == ("needs", [products["bun"]])
    assert said["with_ids"] == [products["burger"]]
    assert r.json()["not_understood"] == ["nothing sad"]
    assert rules(phone) == before  # reading keeps nothing
    empty = {"with_words": "", "with_ids": [], "times": 1, "weekdays": [], "meals": []}
    helper.said = RuleAnswer.model_validate(
        {
            "rules": [
                empty | rule("unused", "sushi", 9999),
                empty | rule("eat_out", "", weekdays=[5, 9], meals=["lunch"]),
                empty | rule("at_most", "eggs", products["egg"], times=99),
            ],
            "not_understood": [],
        }
    )
    again = ask(phone, "rule", text="x").json()
    assert [(x["kind"], x["times"], x["weekdays"]) for x in again["rules"]] == [
        ("eat_out", 1, [5]),
        ("at_most", 7, []),
    ]
    assert again["not_understood"] == ["sushi"]


def test_a_meal_asked_for_in_words(
    phone: TestClient,
    helper: FixedHelper,
    products: dict[str, int],
) -> None:
    keep(phone, "rule-key-1", rule("unused", "Egg", products["egg"]))
    helper.meals, helper.not_found = [[products["egg"], products["bun"]]], ["sushi"]
    r = ask(phone, "idea", meal="lunch", kcal=600, text="egg on a bun, and sushi")
    assert r.status_code == 200, r.text
    (option,) = r.json()["options"]  # the user's own words win over a rule
    assert [x["product_id"] for x in option["lines"]] == helper.meals[0]
    assert r.json()["not_found"] == ["sushi"]
    assert "<asked>\negg on a bun, and sushi\n</asked>" in helper.prompts[-1]
    # An idea of the model's own does not.
    r = ask(phone, "idea", meal="lunch", kcal=600)
    assert r.json()["code"] == "reader_unavailable"


def test_other_meals_and_one_put_together(phone: TestClient, products: dict[str, int]) -> None:
    day = (w.TODAY + timedelta(1)).isoformat()
    r = ask(phone, "options", day=day, meal="lunch", kcal=700, others=[products["egg"]])
    assert r.status_code == 200, r.text
    assert r.json()["options"]
    mine = [products["bun"], products["yogurt"]]
    r = ask(phone, "options", day=day, meal="lunch", kcal=700, product_ids=mine)
    (built,) = r.json()["options"]
    assert [x["product_id"] for x in built["lines"]] == mine
    small = ask(phone, "options", day=day, meal="lunch", kcal=300, product_ids=mine).json()
    assert small["options"][0]["kcal"] < built["kcal"]  # the amounts follow the room there is
    for kind in ("options", "rule"):
        phone.headers.pop("authorization", None)
        assert ask(phone, kind).status_code == 401
