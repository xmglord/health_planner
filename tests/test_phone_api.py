"""The phone's API end to end (ADR 0009; requirements section 9)."""

import json
import logging
import os
import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
import sqlalchemy as sa
from starlette.testclient import TestClient

from health_planner.api import phone
from health_planner.app import build_app
from health_planner.auth import android
from health_planner.config import AuthSettings, Settings
from health_planner.db import schema as t
from health_planner.service import plan
from tests import phone_world as w
from tests.fake_dishes import FixedDishes
from tests.fake_trainer import FixedTrainer
from tests.fake_watch import DoneWatch
from tests.fake_week import FixedHelper
from tests.test_auth import (
    CODE,
    DOCUMENTS,
    GOOGLE_AUTHORIZE,
    GOOGLE_TOKEN,
    OWNER,
    PUBLIC_URL,
    RESOURCE,
    WEB,
    FakeWorld,
    authorize,
    sign_in,
)

CERT = "AB:" * 31 + "CD"
PHONE = f"{PUBLIC_URL}/clients/android.json"
REDIRECT = f"{PUBLIC_URL}/app/callback"
SNAPSHOT = "/api/v1/snapshot"
AUTH = AuthSettings(
    public_url=PUBLIC_URL,
    owner_email=OWNER,
    google_client_id="google-client",
    google_client_secret="google-secret",  # noqa: S106 - a test value
    google_authorization_endpoint=GOOGLE_AUTHORIZE,
    google_token_endpoint=GOOGLE_TOKEN,
    cimd_documents=DOCUMENTS,
    android_cert_sha256=(CERT,),
)


@pytest.fixture
def world() -> FakeWorld:
    return FakeWorld()


@pytest.fixture
def products(engine: sa.Engine) -> dict[str, int]:
    return w.seed(engine)


def serve(
    engine: sa.Engine,
    world: FakeWorld,
    auth: AuthSettings,
    settings: Settings = w.SETTINGS,
    watch: DoneWatch | None = None,
    helper: FixedHelper | None = None,
    dish_reader: FixedDishes | None = None,
    trainer: FixedTrainer | None = None,
) -> TestClient:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(world.handle))
    app = build_app(
        replace(settings, auth=auth),
        engine,
        http,
        now=lambda: w.NOW,
        watch=watch or DoneWatch(),
        week_helper=helper or FixedHelper(),
        dish_reader=dish_reader or FixedDishes(),
        trainer=trainer or FixedTrainer(),
    )
    return TestClient(app, base_url=PUBLIC_URL)


@pytest.fixture
def server(engine: sa.Engine, world: FakeWorld, products: dict[str, int]) -> Iterator[TestClient]:
    with serve(engine, world, AUTH) as c:
        yield c


def token(c: TestClient, world: FakeWorld, client_id: str, redirect: str) -> str:
    response, verifier = sign_in(c, world, client_id, redirect)
    code = httpx2.URL(response.headers["location"]).params["code"]
    issued = c.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect,
            "client_id": client_id,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert issued.status_code == 200, issued.text
    return str(issued.json()["access_token"])


@pytest.fixture
def signed_in(server: TestClient, world: FakeWorld) -> TestClient:
    server.headers["authorization"] = f"Bearer {token(server, world, PHONE, REDIRECT)}"
    return server


def write(c: TestClient, kind: str, key: str = "key-00000001", **fields: Any) -> httpx2.Response:
    body = {"key": key, "occurred_at": w.at(w.TODAY, 14).isoformat()} | fields
    return c.post(f"/api/v1/{kind}", json=body)


def today(c: TestClient) -> dict[str, Any]:
    days = c.get(SNAPSHOT).json()["days"]
    return next(d for d in days if d["day"] == w.TODAY.isoformat())


def pending(c: TestClient, meal: str) -> list[dict[str, Any]]:
    return [p for p in today(c)["unconfirmed_plan"] if p["meal"] == meal]


# Who gets in --------------------------------------------------------------------------------------


def test_the_phone_signs_in_and_reads(signed_in: TestClient) -> None:
    body = signed_in.get(SNAPSHOT).json()
    assert body["current_day"] == w.TODAY.isoformat()
    assert len(body["days"]) == phone.PAST_DAYS + phone.NEXT_DAYS + 1


def test_no_token_or_a_bad_one_is_refused(server: TestClient) -> None:
    for headers in ({}, {"authorization": "Bearer nope"}, {"authorization": "Basic eDp5"}):
        for call in (
            server.get(SNAPSHOT, headers=headers),
            server.post("/api/v1/weigh_in", headers=headers),
        ):
            assert call.status_code == 401
            assert call.headers["www-authenticate"] == "Bearer"


def test_a_token_of_another_client_is_refused(server: TestClient, world: FakeWorld) -> None:
    other = token(server, world, WEB, "https://claude.ai/api/mcp/auth_callback")
    r = server.get(SNAPSHOT, headers={"authorization": f"Bearer {other}"})
    assert r.status_code == 401


def test_only_its_own_redirect(server: TestClient) -> None:
    assert authorize(server, PHONE, REDIRECT).status_code == 302
    for redirect in ("http://localhost/callback", f"{REDIRECT}/x", "https://evil.example.test/"):
        assert authorize(server, PHONE, redirect).status_code == 400


def test_without_a_certificate_there_is_no_phone(
    engine: sa.Engine, world: FakeWorld, products: dict[str, int]
) -> None:
    with serve(engine, world, replace(AUTH, android_cert_sha256=())) as c:
        assert authorize(c, PHONE, REDIRECT).status_code == 400
        for path in (SNAPSHOT, "/.well-known/assetlinks.json", "/clients/android.json"):
            assert c.get(path).status_code == 404


def test_what_android_reads_to_trust_the_link(server: TestClient) -> None:
    (link,) = server.get("/.well-known/assetlinks.json").json()
    assert link["target"]["package_name"] == android.PACKAGE
    assert link["target"]["sha256_cert_fingerprints"] == [CERT]
    assert server.get("/clients/android.json").json()["client_id"] == PHONE


def test_the_fallback_page_escapes_the_query(server: TestClient) -> None:
    page = server.get(
        "/app/callback",
        params={"code": "x", "state": '"><script>'},
        headers={"host": "evil.example.test"},
    ).text
    assert "<script>" not in page
    assert "evil" not in page
    assert f"package={android.PACKAGE}" in page


# The snapshot -------------------------------------------------------------------------------------


def test_an_unchanged_snapshot_is_not_sent_again(signed_in: TestClient) -> None:
    first = signed_in.get(SNAPSHOT)
    assert first.headers["content-encoding"] == "gzip"
    again = signed_in.get(SNAPSHOT, headers={"if-none-match": first.headers["etag"]})
    assert (again.status_code, again.content) == (304, b"")
    write(signed_in, "weigh_in", weight_kg=63.0)
    changed = signed_in.get(SNAPSHOT, headers={"if-none-match": first.headers["etag"]})
    assert changed.status_code == 200


def test_the_contract_is_the_committed_one(signed_in: TestClient) -> None:
    """The app is tested against these files. UPDATE_CONTRACT=1 rewrites them after a change."""
    snapshot = json.dumps(signed_in.get(SNAPSHOT).json(), indent=1, ensure_ascii=False) + "\n"
    for path, text in (
        (w.CONTRACT / "snapshot.json", snapshot),
        (w.CONTRACT / "schema.json", phone.render_schema()),
    ):
        if os.environ.get("UPDATE_CONTRACT"):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        assert path.read_text() == text, f"{path.name} is stale"


def test_the_phones_own_requests(signed_in: TestClient) -> None:
    """What the app's code writes, applied here; it checks its offline totals on the answers."""
    requests = json.loads((w.CONTRACT / "requests.json").read_text())
    answers = []
    for request in requests:
        r = signed_in.post(f"/api/v1/{request['path']}", json=request["body"])
        assert r.status_code == 200, (request["path"], r.text)
        answers.append(r.json()["day"])
    text = json.dumps(answers, indent=1, ensure_ascii=False) + "\n"
    after = signed_in.get(SNAPSHOT).json()
    pantry = {"stock": after["stock"], "shopping": after["shopping"]}
    for name, content in (
        ("responses.json", text),
        ("pantry.json", json.dumps(pantry, indent=1, ensure_ascii=False) + "\n"),
    ):
        path = w.CONTRACT / name
        if os.environ.get("UPDATE_CONTRACT"):
            path.write_text(content)
        assert path.read_text() == content, f"{name} is stale"


# Training -----------------------------------------------------------------------------------------


def ask(c: TestClient, kind: str, **body: Any) -> httpx2.Response:
    return c.post(f"/api/v1/training/{kind}", json={"day": w.TODAY.isoformat()} | body)


def test_a_session_from_the_proposal_to_the_next_one(signed_in: TestClient) -> None:
    """The whole tab, call by call. The app is tested on these answers; its own requests are the
    committed ones."""
    requests = json.loads((w.CONTRACT / "training_requests.json").read_text())
    answers: dict[str, Any] = {}
    for request in requests:
        r = signed_in.post(f"/api/v1/training/{request['path']}", json=request["body"])
        assert r.status_code == 200, (request["path"], r.text)
        answers[request["path"]] = r.json()
    text = json.dumps(answers, indent=1, ensure_ascii=False) + "\n"
    path = w.CONTRACT / "training_responses.json"
    if os.environ.get("UPDATE_CONTRACT"):
        path.write_text(text)
    assert path.read_text() == text, "training_responses.json is stale"

    assert answers["save"]["on_watch"]
    (reading,) = answers["read"]["readings"]
    assert reading["stored"] is None
    assert [s["questions"] for s in reading["sets"] if s["questions"]] == [["which_exercise"]]
    assert answers["confirm"]["not_placed"] == []
    days = signed_in.get(SNAPSHOT).json()["training"]["days"]
    assert [d["day"] for d in days] == ["2030-03-12", "2030-03-13", "2030-03-14"]
    (done,) = days[1]["done"]
    row = next(e for e in done["exercises"] if e["track"] == "Row")
    assert [s["rir"] for s in row["sets"]] == [2, 1, 0]


def test_a_session_is_changed_before_it_is_saved(signed_in: TestClient) -> None:
    changes = [
        {"exercise": "Plank", "action": "drop", "reason": "phone"},
        {"exercise": "Split squat", "action": "replace", "replacement": "Side bend",
         "reason": "phone"},
        {"exercise": "Row", "action": "override", "targets": [6, 6], "load": {}, "reason": "phone"},
    ]  # fmt: skip
    p = ask(signed_in, "propose", changes=changes).json()
    assert [x["exercise"] for x in p["exercises"]] == [
        "Ring row", "Side bend", "Diamond push-up", "Push-up",
    ]  # fmt: skip
    assert (p["exercises"][0]["targets"], p["exercises"][0]["kind"]) == ([6, 6], "override")
    options = signed_in.get(SNAPSHOT).json()["training"]["exercises"]
    row = next(e for e in options if e["name"] == "Ring row")
    assert [o["load_kg"] for o in row["loads"]] == [0, 1, 3, 6, 8]


def test_a_second_session_can_repeat_an_exercise(signed_in: TestClient) -> None:
    """Two activities of the watch are two sessions; the same one is still stored once."""
    for n, kind in enumerate(("Full body", "Core")):
        p = ask(signed_in, "propose", session_type=kind).json()
        ask(signed_in, "save", key=f"key-0000000{n}", proposal_id=p["proposal_id"])
        (reading,) = ask(signed_in, "read").json()["readings"]
        answers = [{"index": len(reading["sets"]), "discard": True}]
        r = ask(signed_in, "confirm", key=f"confirm-{n}", activity_id=reading["activity_id"],
                answers=answers)  # fmt: skip
        assert r.status_code == 200, r.text
    done = signed_in.get(SNAPSHOT).json()["training"]["days"][1]["done"]
    assert [any(e["track"] == "Plank" for e in s["exercises"]) for s in done] == [True, True]


def test_a_session_that_did_not_reach_the_watch_is_sent_later(
    engine: sa.Engine, world: FakeWorld, products: dict[str, int]
) -> None:
    watch = DoneWatch()
    watch.down = True
    with serve(engine, world, AUTH, watch=watch) as c:
        c.headers["authorization"] = f"Bearer {token(c, world, PHONE, REDIRECT)}"
        proposal = ask(c, "propose").json()["proposal_id"]
        first = ask(c, "save", key="key-00000001", proposal_id=proposal).json()
        assert (first["on_watch"], bool(first["watch_problem"])) == (False, True)
        assert len(first["training_day"]["planned"]) == 1
        watch.down = False
        assert ask(c, "save", key="key-00000002").json()["on_watch"]
        assert len(watch.sent) == 1


def test_training_refusals(signed_in: TestClient, world: FakeWorld, engine: sa.Engine) -> None:
    assert ask(signed_in, "propose", session_type="Swimming").status_code == 404
    assert ask(signed_in, "propose", surprise=1).status_code == 422
    assert ask(signed_in, "save", key="key-00000001", proposal_id=99).status_code == 404
    del signed_in.headers["authorization"]
    assert ask(signed_in, "read").status_code == 401


def test_without_the_training_tools_the_phone_has_none(
    engine: sa.Engine, world: FakeWorld, products: dict[str, int]
) -> None:
    with serve(engine, world, AUTH, replace(w.SETTINGS, training_tools=False)) as c:
        c.headers["authorization"] = f"Bearer {token(c, world, PHONE, REDIRECT)}"
        assert c.get(SNAPSHOT).json()["training"] is None
        assert ask(c, "propose").status_code == 404


# Writes -------------------------------------------------------------------------------------------


def as_weighed(lines: list[dict[str, Any]], factor: float = 1.0) -> list[dict[str, Any]]:
    return [
        {"plan_item_id": p["id"]}
        | ({"quantity": {"value": p["quantity"] * factor, "unit": "g"}} if p["unit"] == "g" else {})
        for p in lines
    ]


def test_confirm_a_meal_and_retry_it(signed_in: TestClient, engine: sa.Engine) -> None:
    lines = as_weighed(pending(signed_in, "lunch"))
    fields: dict[str, Any] = {"day": w.TODAY.isoformat(), "meal": "lunch", "lines": lines}
    first = write(signed_in, "confirm_meal", **fields)
    assert first.status_code == 200, first.text
    again = write(signed_in, "confirm_meal", **fields)
    assert again.json() == first.json()
    lunch = [e for e in first.json()["day"]["entries"] if e["meal"] == "lunch"]
    assert len(lunch) == len(lines)
    assert {e["logged_at"] for e in lunch} == {"2030-03-13T20:00:00Z"}  # when it was eaten
    other = write(signed_in, "confirm_meal", **fields | {"lines": as_weighed(lines_of(lines), 2)})
    assert (other.status_code, other.json()["code"]) == (409, "idempotency_conflict")


def lines_of(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"id": x["plan_item_id"], "unit": "g", "quantity": x["quantity"]["value"]} for x in lines
    ]


def test_a_plan_that_changed_is_not_confirmed(signed_in: TestClient, engine: sa.Engine) -> None:
    lines = as_weighed(pending(signed_in, "lunch"))
    with engine.begin() as conn:
        conn.execute(
            sa.update(t.plan_item)
            .where(t.plan_item.c.id == lines[0]["plan_item_id"])
            .values(removed_at=w.NOW)
        )
    r = write(signed_in, "confirm_meal", day=w.TODAY.isoformat(), meal="lunch", lines=lines)
    assert (r.status_code, r.json()["code"]) == (409, "plan_changed")
    assert not [e for e in today(signed_in)["entries"] if e["meal"] == "lunch"]


def test_a_line_not_eaten_leaves_the_plan(signed_in: TestClient) -> None:
    lines = as_weighed(pending(signed_in, "lunch"))
    lines[1] = {"plan_item_id": lines[1]["plan_item_id"], "removed": True}
    r = write(signed_in, "confirm_meal", day=w.TODAY.isoformat(), meal="lunch", lines=lines)
    assert not [p for p in r.json()["day"]["unconfirmed_plan"] if p["meal"] == "lunch"]
    assert len([e for e in r.json()["day"]["entries"] if e["meal"] == "lunch"]) == 2


def test_a_meal_weighed_ahead_is_eaten_later(
    signed_in: TestClient, engine: sa.Engine, products: dict[str, int]
) -> None:
    day = w.TODAY.isoformat()
    before = today(signed_in)
    planned = [p for p in before["unconfirmed_plan"] if p["meal"] == "lunch"]
    lines = as_weighed(planned, 1.1)
    lines[1] = {"plan_item_id": lines[1]["plan_item_id"], "removed": True}
    r = write(signed_in, "prepare_meal", day=day, meal="lunch", lines=lines)
    assert r.status_code == 200, r.text
    after = r.json()["day"]
    assert after["totals"] == before["totals"]  # nothing eaten yet
    ready = [p for p in after["unconfirmed_plan"] if p["meal"] == "lunch"]
    assert [p["quantity"] for p in ready] == [planned[0]["quantity"], planned[2]["quantity"]]
    grams = [x["quantity"]["value"] for x in (lines[0], lines[2])]
    assert [p["prepared_quantity"] for p in ready] == grams

    # The chat confirms it with no weights: they are already there.
    with engine.begin() as conn:
        logged = plan.confirm_planned(conn, w.TODAY, "lunch", [], w.POLICY, w.NOW)
    assert [(e.quantity, e.provenance) for e in logged.entries] == [(g, "weighed") for g in grams]


def test_weighing_again_replaces_the_first(signed_in: TestClient) -> None:
    day = w.TODAY.isoformat()
    lines = pending(signed_in, "lunch")
    for n, factor in enumerate((1.0, 1.2)):
        r = write(
            signed_in, "prepare_meal", f"key-0000001{n}",
            day=day, meal="lunch", lines=as_weighed(lines, factor),
        )  # fmt: skip
        assert r.status_code == 200, r.text
    assert [p["prepared_quantity"] for p in pending(signed_in, "lunch")] == [
        p["quantity"] * 1.2 for p in lines
    ]


def test_a_meal_is_not_left_ready_without_its_weights(signed_in: TestClient) -> None:
    lines = as_weighed(pending(signed_in, "lunch"))
    bad: list[tuple[list[dict[str, Any]], int, str]] = [
        ([{"plan_item_id": x["plan_item_id"]} for x in lines], 422, "invalid_argument"),
        ([x | {"quantity": {"value": 1, "unit": "piece"}} for x in lines], 422, "invalid_argument"),
        (lines[:1], 409, "plan_changed"),
    ]
    for wrong, status, code in bad:
        r = write(signed_in, "prepare_meal", day=w.TODAY.isoformat(), meal="lunch", lines=wrong)
        assert (r.status_code, r.json()["code"]) == (status, code)
    assert all(p["prepared_quantity"] is None for p in pending(signed_in, "lunch"))


def test_pieces_left_ready_with_their_grams(signed_in: TestClient, engine: sa.Engine) -> None:
    """Eggs are planned in pieces and weighed: the grams are eaten, the pieces leave the pantry."""
    day = w.TODAY.isoformat()
    first = pending(signed_in, "dinner")
    shake = next(p for p in first if p["unit"] == "piece")
    assert shake["piece_weight_g"] == 330

    def prepare(key: str, grams: float) -> Any:
        lines = as_weighed(first)
        for line in lines:
            if line["plan_item_id"] == shake["id"]:
                line |= {"quantity": {"value": grams, "unit": "g"}, "pieces": 1}
        return write(signed_in, "prepare_meal", key, day=day, meal="dinner", lines=lines)

    assert prepare("key-pieces-1", 34).json()["code"] == "out_of_range"
    assert prepare("key-pieces-2", 345).status_code == 200
    ready = next(p for p in pending(signed_in, "dinner") if p["id"] == shake["id"])
    assert (ready["prepared_quantity"], ready["prepared_g"]) == (1, 345)

    with engine.begin() as conn:
        logged = plan.confirm_planned(conn, w.TODAY, "dinner", [], w.POLICY, w.NOW)
    entry = next(e for e in logged.entries if e.plan_item_id == shake["id"])
    assert (entry.quantity, entry.unit, entry.pieces, entry.provenance) == (345, "g", 1, "weighed")

    r = write(
        signed_in, "correct_entry", "key-pieces-3",
        day=day, entry_id=entry.id, remove=True, still_planned=True,
    )  # fmt: skip
    again = next(p for p in r.json()["day"]["unconfirmed_plan"] if p["id"] == shake["id"])
    assert (again["prepared_quantity"], again["prepared_g"]) == (1, 345)


def test_the_plan_is_cut_and_put_back(signed_in: TestClient) -> None:
    day = w.TODAY.isoformat()
    first = pending(signed_in, "dinner")
    line = next(p for p in first if p["unit"] == "g")

    def adjust(key: str, value: float, unit: str = "g") -> Any:
        lines = [{"plan_item_id": line["id"], "quantity": {"value": value, "unit": unit}}]
        return write(signed_in, "adjust_plan", key, day=day, lines=lines)

    r = adjust("key-adjust-1", line["quantity"] / 2)
    assert r.status_code == 200, r.text
    cut = next(p for p in pending(signed_in, "dinner") if p["id"] == line["id"])
    assert (cut["quantity"], cut["adjusted_from"]) == (line["quantity"] / 2, line["quantity"])
    assert cut["nutrients"]["kcal"] == pytest.approx(line["nutrients"]["kcal"] / 2)

    assert adjust("key-adjust-2", 1, "piece").json()["code"] == "invalid_argument"
    assert adjust("key-adjust-3", line["quantity"]).status_code == 200
    assert pending(signed_in, "dinner") == first

    # Once it is on the plate, the plan of that meal no longer changes.
    weighed = [
        {
            "plan_item_id": p["id"],
            "quantity": {"value": p["quantity"], "unit": p["unit"]},
        }
        for p in first
    ]
    r = write(signed_in, "prepare_meal", "key-prepare", day=day, meal="dinner", lines=weighed)
    assert r.status_code == 200, r.text
    r = adjust("key-adjust-4", 50)
    assert (r.status_code, r.json()["code"]) == (409, "plan_changed")


def test_a_planned_meal_is_edited(signed_in: TestClient, products: dict[str, int]) -> None:
    tomorrow = (w.TODAY + timedelta(1)).isoformat()

    def lunch() -> list[dict[str, Any]]:
        days = signed_in.get(SNAPSHOT).json()["days"]
        plan = next(d for d in days if d["day"] == tomorrow)["plan"]
        return [p for p in plan if p["meal"] == "lunch"]

    burger, bun, cheese = lunch()

    def change(key: str, **fields: Any) -> Any:
        return write(signed_in, "change_meal", key, day=tomorrow, meal="lunch", **fields)

    r = change(
        "key-change-1",
        removed=[bun["id"]],
        changed=[{"plan_item_id": burger["id"], "quantity": {"value": 200, "unit": "g"}}],
        added=[{"product_id": products["egg"], "quantity": {"value": 2, "unit": "piece"}}],
    )
    assert r.status_code == 200, r.text
    after = lunch()
    assert [(p["product_name"], p["quantity"], p["unit"]) for p in after] == [
        (burger["product_name"], 200, "g"),
        (cheese["product_name"], 30, "g"),
        ("Egg", 2, "piece"),
    ]
    assert after[0]["id"] == burger["id"]  # what the phone still says of it finds it
    assert after[2]["planned_time"] == burger["planned_time"]
    assert r.json()["day"]["plan"] == [
        p for d in signed_in.get(SNAPSHOT).json()["days"] if d["day"] == tomorrow for p in d["plan"]
    ]

    assert change("key-change-2", removed=[bun["id"]]).json()["code"] == "plan_changed"
    assert change("key-change-3").json()["code"] == "invalid_argument"
    both = [{"plan_item_id": burger["id"], "quantity": {"value": 90, "unit": "g"}}]
    assert change("key-change-4", removed=[burger["id"]], changed=both).status_code == 422
    unknown = [{"product_id": 9999, "quantity": {"value": 1, "unit": "g"}}]
    refused = change("key-change-5", removed=[burger["id"]], added=unknown)
    assert refused.json()["code"] == "not_found"
    assert lunch() == after  # all of it or nothing


def test_a_planned_meal_will_be_eaten_out(signed_in: TestClient, products: dict[str, int]) -> None:
    tomorrow = (w.TODAY + timedelta(1)).isoformat()

    def change(key: str, **fields: Any) -> Any:
        return write(signed_in, "change_meal", key, day=tomorrow, meal="lunch", **fields)

    def lunch(r: Any) -> list[dict[str, Any]]:
        return [p for p in r.json()["day"]["plan"] if p["meal"] == "lunch"]

    r = change("key-out-0001", out_text="Eating out")
    assert r.status_code == 200, r.text
    (out,) = lunch(r)
    assert (out["placeholder_text"], out["product_id"], out["status"]) == (
        "Eating out", None, "pending",
    )  # fmt: skip
    others = {p["meal"] for p in r.json()["day"]["plan"]}
    assert others > {"lunch"}
    # Better at home after all.
    egg = [{"product_id": products["egg"], "quantity": {"value": 2, "unit": "piece"}}]
    assert change("key-out-0002", out_text="Eating out", added=egg).status_code == 422
    r = change("key-out-0003", removed=[out["id"]], added=egg)
    assert [p["product_name"] for p in lunch(r)] == ["Egg"]


def test_a_meal_with_nothing_planned_gets_food(
    signed_in: TestClient, products: dict[str, int]
) -> None:
    added = [{"product_id": products["yogurt"], "quantity": {"value": 120, "unit": "g"}}]
    day = w.TODAY.isoformat()
    r = write(signed_in, "change_meal", day=day, meal="snack", added=added)
    (snack,) = [p for p in r.json()["day"]["plan"] if p["meal"] == "snack"]
    assert (snack["quantity"], snack["planned_time"], snack["status"]) == (120, None, "pending")
    past = (w.TODAY - timedelta(1)).isoformat()
    r = write(signed_in, "change_meal", "key-past-01", day=past, meal="snack", added=added)
    assert (r.status_code, r.json()["code"]) == (422, "invalid_argument")


def test_a_day_ahead_gets_its_type(signed_in: TestClient) -> None:
    day = (w.TODAY + timedelta(2)).isoformat()
    r = write(signed_in, "update_day", day=day, planned_type="rest")
    assert r.json()["day"]["day_type"]["planned"] == "rest"
    assert r.json()["day"]["day_type"]["actual"] is None
    assert r.json()["day"]["target"]["kcal"] == 2000


def test_the_pantry_is_counted(signed_in: TestClient, products: dict[str, int]) -> None:
    def on_hand(key: str) -> float:
        stock = signed_in.get(SNAPSHOT).json()["stock"]
        return float(next(x["stock"] for x in stock if x["product_id"] == products[key]))

    def move(kind: str, key: str, product: str, **fields: Any) -> Any:
        return write(signed_in, kind, key, product_id=products[product], **fields)

    counted = {"value": 13, "unit": "piece"}
    r = move("recount", "key-count-1", "bun", counted=counted)
    assert r.json()["day"] is None
    assert on_hand("bun") == 13 * 62
    assert move("recount", "key-count-1", "bun", counted=counted).status_code == 200
    out = {"value": 2, "unit": "piece"}
    move("stock_out", "key-out-1", "bun", reason="waste", quantity=out)
    assert on_hand("bun") == 11 * 62
    move("stock_out", "key-out-2", "bun", reason="other_use")
    assert on_hand("bun") == 0
    nothing = move("stock_out", "key-out-3", "bun", reason="other_use")
    assert nothing.json()["code"] == "invalid_argument"
    move("recount", "key-count-2", "yogurt", counted={"value": 0, "unit": "g"})
    assert on_hand("yogurt") == 0
    assert move("stock_out", "key-out-4", "bun", reason="eaten").status_code == 422


def test_a_package_that_held_more_is_finished_not_owed(
    signed_in: TestClient, products: dict[str, int]
) -> None:
    def on_hand() -> float:
        stock = signed_in.get(SNAPSHOT).json()["stock"]
        return float(next(x["stock"] for x in stock if x["product_id"] == products["yogurt"]))

    def eat(key: str, grams: float) -> int:
        item = {"product_id": products["yogurt"], "provenance": "weighed",
                "quantity": {"value": grams, "unit": "g"}}  # fmt: skip
        r = write(signed_in, "log_intake", key, day=w.TODAY.isoformat(), meal="snack", items=[item])
        assert r.status_code == 200, r.text
        return int(max(e["id"] for e in r.json()["day"]["entries"]))

    count = {"product_id": products["yogurt"], "counted": {"value": 200, "unit": "g"}}
    write(signed_in, "recount", "key-settle-0", **count)
    entry = eat("key-settle-1", 205)
    assert on_hand() == 0
    write(
        signed_in, "correct_entry", "key-settle-2",
        day=w.TODAY.isoformat(), entry_id=entry, remove=True,
    )  # fmt: skip
    assert on_hand() == 200  # taking it back undoes both
    eat("key-settle-3", 300)
    assert on_hand() == -100


def test_a_product_leaves_the_catalog(signed_in: TestClient, products: dict[str, int]) -> None:
    def names() -> list[str]:
        return [p["name"] for p in signed_in.get(SNAPSHOT).json()["products"]]

    before = today(signed_in)
    planned = write(signed_in, "retire_product", "key-retire-1", product_id=products["yogurt"])
    assert planned.json()["code"] == "invalid_argument"  # the week still counts on it
    gone = products["popcorn"]
    r = write(signed_in, "retire_product", "key-retire-2", product_id=gone)
    assert (r.status_code, r.json()["day"]) == (200, None), r.text
    assert "Microwave popcorn" not in names()
    assert today(signed_in) == before
    counted = {"value": 1, "unit": "g"}
    again = write(signed_in, "recount", "key-retire-3", product_id=gone, counted=counted)
    assert again.json()["code"] == "not_found"


def test_a_meal_not_eaten_yet_waits_again(signed_in: TestClient) -> None:
    day = w.TODAY.isoformat()
    lines = as_weighed(pending(signed_in, "lunch"), 1.1)
    before = today(signed_in)["totals"]
    r = write(signed_in, "confirm_meal", day=day, meal="lunch", lines=lines)
    for n, e in enumerate(e for e in r.json()["day"]["entries"] if e["meal"] == "lunch"):
        r = write(
            signed_in, "correct_entry", f"key-undo-{n}",
            day=day, entry_id=e["id"], remove=True, still_planned=True,
        )  # fmt: skip
        assert r.status_code == 200, r.text
    assert today(signed_in)["totals"]["kcal"]["value"] == pytest.approx(before["kcal"]["value"])
    grams = [x["quantity"]["value"] for x in lines]
    assert [p["prepared_quantity"] for p in pending(signed_in, "lunch")] == grams


def test_log_correct_and_remove(signed_in: TestClient, products: dict[str, int]) -> None:
    day = w.TODAY.isoformat()
    item = {
        "product_id": products["yogurt"],
        "quantity": {"value": 100, "unit": "g"},
        "provenance": "weighed",
    }
    r = write(signed_in, "log_intake", day=day, meal="snack", items=[item])
    entry = next(e for e in r.json()["day"]["entries"] if e["meal"] == "snack")
    fixed = item | {"quantity": {"value": 150, "unit": "g"}}
    r = write(signed_in, "correct_entry", day=day, entry_id=entry["id"], replacement=fixed)
    entry = next(e for e in r.json()["day"]["entries"] if e["meal"] == "snack")
    assert entry["quantity"] == 150
    r = write(
        signed_in, "correct_entry", "key-00000002", day=day, entry_id=entry["id"], remove=True
    )
    assert not [e for e in r.json()["day"]["entries"] if e["meal"] == "snack"]


def test_a_weigh_in_lands_on_its_own_day(signed_in: TestClient) -> None:
    """Taken offline at 02:00 on the 13th, it belongs to the diet day of the 12th (I11)."""
    r = write(signed_in, "weigh_in", weight_kg=63.2, occurred_at=w.at(w.TODAY, 2).isoformat())
    assert r.json()["day"]["day"] == (w.TODAY - timedelta(1)).isoformat()
    assert [x["code"] for x in r.json()["warnings"]] == ["multiple_weigh_ins"]


def test_a_weight_typed_wrong(signed_in: TestClient, engine: sa.Engine) -> None:
    day = w.TODAY.isoformat()
    at = w.at(w.TODAY, 7).isoformat()
    for w_in in today(signed_in)["weigh_ins"]:
        write(
            signed_in,
            "correct_weigh_in",
            f"key-clear-{w_in['id']}",
            day=day,
            weigh_in_id=w_in["id"],
        )
    write(signed_in, "weigh_in", "key-weigh-1", weight_kg=36.4, fat_pct=20, occurred_at=at)
    write(signed_in, "weigh_in", "key-weigh-2", weight_kg=63.9, occurred_at=at)
    wrong, second = today(signed_in)["weigh_ins"]
    assert (wrong["counts_for_day"], second["counts_for_day"]) == (True, False)

    def correct(key: str, weigh_in: int, **fields: Any) -> Any:
        return write(signed_in, "correct_weigh_in", key, day=day, weigh_in_id=weigh_in, **fields)

    bad = correct("key-fix-0", wrong["id"], replacement={"weight_kg": 6.34})
    assert bad.json()["code"] == "out_of_range"
    fixed = correct("key-fix-1", wrong["id"], replacement={"weight_kg": 63.4, "fat_pct": 20})
    left = {x["weight_kg"]: x for x in fixed.json()["day"]["weigh_ins"]}
    assert set(left) == {63.4, 63.9}
    assert left[63.4]["counts_for_day"]
    assert left[63.4]["measured_at"] == wrong["measured_at"]
    assert signed_in.get(SNAPSHOT).json()["weight"]["days"][-1]["weigh_in"]["weight_kg"] == 63.4

    # Taken back, the other one counts; the same one is not taken back twice.
    assert correct("key-fix-2", wrong["id"]).json()["code"] == "not_found"
    after = correct("key-fix-3", left[63.4]["id"]).json()["day"]["weigh_ins"]
    assert [(x["weight_kg"], x["counts_for_day"]) for x in after] == [(63.9, True)]
    with engine.connect() as conn:  # nothing is erased
        kept = conn.execute(
            sa.text("SELECT count(*) FROM body_measurement WHERE removed_at IS NOT NULL")
        )
        assert kept.scalar_one() >= 2


def test_close_a_day_and_buy(signed_in: TestClient, products: dict[str, int]) -> None:
    r = write(signed_in, "update_day", day=w.TODAY.isoformat(), actual_type="rest", close=True)
    assert r.json()["day"]["closed"] is True
    assert r.json()["day"]["target"]["kcal"] == 2000
    r = write(
        signed_in,
        "purchase",
        product_id=products["yogurt"],
        quantity={"value": 1, "unit": "package"},
    )
    assert r.json() == {"warnings": [], "day": None}


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"weight_kg": 20}, "out_of_range"),
        (
            {"weight_kg": 63, "occurred_at": (w.NOW + timedelta(hours=1)).isoformat()},
            "out_of_range",
        ),
        (
            {"weight_kg": 63, "occurred_at": (w.NOW - timedelta(days=60)).isoformat()},
            "out_of_range",
        ),
        ({"weight_kg": 63, "occurred_at": "2030-03-13T07:00:00"}, "invalid_argument"),
        ({"weight_kg": "a secret"}, "invalid_argument"),
        ({"weight_kg": 63, "unknown": 1}, "invalid_argument"),
        ({"weight_kg": 63, "key": "short"}, "invalid_argument"),
    ],
)
def test_refusals_write_nothing(
    signed_in: TestClient, engine: sa.Engine, fields: dict[str, Any], code: str
) -> None:
    def count() -> int:
        with engine.connect() as conn:
            return int(conn.scalar(sa.select(sa.func.count()).select_from(t.body_measurement)) or 0)

    before = count()
    r = write(signed_in, "weigh_in", **fields)
    assert (r.status_code, r.json()["code"]) == (422, code)
    assert "secret" not in r.text
    assert count() == before


def test_a_large_body_is_refused(signed_in: TestClient) -> None:
    r = signed_in.post("/api/v1/log_intake", content=b"x" * (phone.MAX_BODY + 1))
    assert r.status_code == 413


def test_the_log_names_the_call_and_nothing_else(
    signed_in: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="health_planner")
    write(signed_in, "weigh_in", weight_kg=61.7)
    write(signed_in, "weigh_in", "key-00000009", weight_kg=20)
    lines = [json.loads(r.getMessage()) for r in caplog.records if r.name.endswith("request")]
    assert lines[0]["tool"] == "phone_weigh_in"
    assert lines[0]["client_id"] == PHONE
    assert {"event": "tool_refused", "tool": "phone_weigh_in", "code": "out_of_range"} in lines
    assert "61.7" not in json.dumps(lines)


def test_claude_still_signs_in(server: TestClient, world: FakeWorld) -> None:
    assert token(server, world, CODE, "http://localhost:3118/callback")


def test_the_snapshot_is_quick(signed_in: TestClient) -> None:
    """R9.4 budgets 300 ms on the server; this only catches it getting several times slower."""
    started = time.perf_counter()
    signed_in.get(SNAPSHOT)
    assert time.perf_counter() - started < 2


def test_the_clock_of_the_fixture() -> None:
    assert w.NOW.astimezone(w.TZ) == datetime(2030, 3, 13, 14, 15, tzinfo=w.TZ)
