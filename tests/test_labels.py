"""Labels read from a photo, and the product they become (ADR 0010; requirements R9.25-R9.28)."""

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from typing import Any

import anthropic
import httpx2
import pytest
import sqlalchemy as sa
from starlette.testclient import TestClient

from health_planner.app import build_app
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.service import labels
from health_planner.service.labels import Printed, Transcription, to_reading
from health_planner.service.model_calls import Claude, Meter, Usage
from tests import phone_world as w
from tests.test_auth import PUBLIC_URL, FakeWorld
from tests.test_phone_api import AUTH, PHONE, REDIRECT, SNAPSHOT, today, token, write

PHOTO = labels.JPEG + b"not really a picture"
GUMMIES = Transcription(
    is_label=True,
    name=" Fruit gummies ",
    brand="",
    unit="g",
    figures=[
        Printed(field="basis", value=30),
        Printed(field="kcal", value=99),
        Printed(field="protein_g", value=1.5),
        Printed(field="fat_g", value=0),
        Printed(field="carbs_g", value=23.4),
        Printed(field="portion", value=30),
        Printed(field="portion_pieces", value=10),
    ],
)


class FakeReader:
    def __init__(self) -> None:
        self.answer: Transcription | None = GUMMIES
        self.usage = Usage("claude-haiku-5-5", 6000, 400)
        self.calls = 0

    def read(self, image: bytes) -> tuple[Transcription | None, Usage]:
        self.calls += 1
        return self.answer, self.usage


@pytest.fixture
def reader() -> FakeReader:
    return FakeReader()


@pytest.fixture
def phone(engine: sa.Engine, reader: FakeReader) -> Iterator[TestClient]:
    w.seed(engine)
    world = FakeWorld()
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(world.handle))
    settings = replace(w.SETTINGS, auth=AUTH, label_monthly_usd=0.002)
    app = build_app(settings, engine, http, now=lambda: w.NOW, label_reader=reader)
    with TestClient(app, base_url=PUBLIC_URL) as c:
        c.headers["authorization"] = f"Bearer {token(c, world, PHONE, REDIRECT)}"
        yield c


def read(c: TestClient, photo: bytes = PHOTO) -> httpx2.Response:
    return c.post("/api/v1/read_label", content=photo)


# Reading ------------------------------------------------------------------------------------------


def test_the_form_gets_what_is_printed(phone: TestClient) -> None:
    body = read(phone).json()
    assert body["name"] == "Fruit gummies"
    assert body["brand"] is None
    assert (body["basis_quantity"], body["basis_unit"], body["kcal"]) == (30, "g", 99)
    assert body["fat_g"] == 0  # a printed zero is a zero
    assert body["sugars_g"] is None  # what is not printed is unknown (I4)
    assert body["piece_weight_g"] == 3


def test_a_figure_given_twice_or_negative_is_left_out() -> None:
    seen = GUMMIES.model_copy(
        update={
            "figures": [
                Printed(field="kcal", value=99),
                Printed(field="kcal", value=330),
                Printed(field="fat_g", value=-1),
                Printed(field="basis", value=0),
            ]
        }
    )
    reading = to_reading(seen)
    assert (reading.kcal, reading.fat_g, reading.basis_quantity) == (None, None, None)


def test_reading_writes_nothing_but_its_cost(phone: TestClient, engine: sa.Engine) -> None:
    before = phone.get(SNAPSHOT).json()["products"]
    assert read(phone).status_code == 200
    assert phone.get(SNAPSHOT).json()["products"] == before
    with engine.connect() as conn:
        row = conn.execute(sa.select(t.model_call)).one()
    assert row.cost_usd == pytest.approx(0.0008)  # 6000 x 0.10 + 400 x 0.50, per million


def test_the_month_has_a_limit(phone: TestClient, engine: sa.Engine, reader: FakeReader) -> None:
    for _ in range(3):  # 0.0024 passes 0.002
        assert read(phone).status_code == 200
    refused = read(phone)
    assert (refused.status_code, refused.json()["code"]) == (409, "budget_reached")
    assert reader.calls == 3
    with engine.begin() as conn:  # last month's spending is not this month's
        conn.execute(sa.update(t.model_call).values(called_at=w.NOW - timedelta(days=30)))
    assert read(phone).status_code == 200


@pytest.mark.parametrize(
    "answer",
    [
        None,
        GUMMIES.model_copy(update={"is_label": False}),
        GUMMIES.model_copy(update={"figures": []}),
    ],
)
def test_nothing_readable_is_said_and_paid(
    phone: TestClient, engine: sa.Engine, reader: FakeReader, answer: Transcription | None
) -> None:
    reader.answer = answer
    r = read(phone)
    assert (r.status_code, r.json()["code"]) == (422, "label_unreadable")
    with engine.connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(t.model_call)).scalar_one() == 1


def test_what_is_not_a_photo_never_reaches_the_model(phone: TestClient, reader: FakeReader) -> None:
    assert read(phone, b"%PDF-1.7").status_code == 422
    assert read(phone, PHOTO + b"x" * labels.MAX_IMAGE).status_code == 413
    phone.headers.pop("authorization")
    assert read(phone).status_code == 401
    assert reader.calls == 0


def test_without_a_key_it_says_so(engine: sa.Engine) -> None:
    unset = labels.Labels(None, Meter(engine, 5, w.TZ, lambda: w.NOW))
    with pytest.raises(DomainError) as refused:
        unset.read(PHOTO)
    assert refused.value.code == "reader_unavailable"


def test_trans_fat_printed_in_milligrams() -> None:
    """Mexican labels print it in mg, beside fats in g: the model says which, code converts."""

    def trans(*figures: tuple[str, float]) -> float | None:
        printed = [Printed.model_validate({"field": f, "value": v}) for f, v in figures]
        return to_reading(GUMMIES.model_copy(update={"figures": printed})).trans_fat_g

    assert trans(("trans_fat_mg", 200)) == 0.2
    assert trans(("trans_fat_g", 0.3)) == 0.3
    assert trans(("trans_fat_g", 0.3), ("trans_fat_mg", 300)) == 0.3
    assert trans(("kcal", 100)) is None


# The call -----------------------------------------------------------------------------------------


def claude(answer: httpx2.Response, seen: list[Any]) -> labels.ClaudeReader:
    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return answer

    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle))
    client = anthropic.Anthropic(api_key="test", http_client=http, max_retries=0)
    return labels.ClaudeReader(Claude("test", "claude-haiku-5-5", client))


def message(text: str, stop_reason: str = "end_turn") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-haiku-5-5",
            "content": [
                {"type": "thinking", "thinking": "", "signature": "x"},
                {"type": "text", "text": text},
            ],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 5000, "output_tokens": 300},
        },
    )


def test_the_photo_and_the_shape_of_the_answer_are_sent() -> None:
    seen: list[Any] = []
    answer, usage = claude(message(GUMMIES.model_dump_json()), seen).read(PHOTO)
    assert answer == GUMMIES
    assert usage == Usage("claude-haiku-5-5", 5000, 300)
    assert seen[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"
    assert seen[0]["output_config"]["format"]["type"] == "json_schema"


@pytest.mark.parametrize(
    "answer", [message("{", "max_tokens"), message("{}"), message("", "refusal")]
)
def test_an_unusable_answer_still_costs(answer: httpx2.Response) -> None:
    read_back, usage = claude(answer, []).read(PHOTO)
    assert read_back is None
    assert usage.cost_usd > 0


@pytest.mark.parametrize(
    ("status", "text", "code"),
    [
        (400, "Your credit balance is too low", "reader_unavailable"),
        (400, "Could not process image", "label_unreadable"),
        (401, "invalid x-api-key", "reader_unavailable"),
        (529, "Overloaded", "reader_unavailable"),
    ],
)
def test_a_refused_call_says_what_the_phone_can_do(status: int, text: str, code: str) -> None:
    body = {"type": "error", "error": {"type": "error", "message": text}}
    with pytest.raises(DomainError) as refused:
        claude(httpx2.Response(status, json=body), []).read(PHOTO)
    assert refused.value.code == code


def test_a_model_without_a_price_is_refused() -> None:
    with pytest.raises(ValueError, match="no price"):
        Claude("key", "claude-unknown")


# Adding the product -------------------------------------------------------------------------------

PRODUCT = {
    "name": "Fruit gummies",
    "category": "one_off",
    "unit": "g",
    "basis_quantity": 30,
    "basis_unit": "g",
    "kcal": 99,
    "protein_g": 1.5,
    "fat_g": 0,
    "carbs_g": 23.4,
    "piece_weight_g": 3,
}
SIXTY = {"value": 60, "unit": "g"}
EATEN = {"day": w.TODAY.isoformat(), "meal": "snack", "quantity": SIXTY, "provenance": "weighed"}


def product(c: TestClient) -> dict[str, Any]:
    found = [p for p in c.get(SNAPSHOT).json()["products"] if p["name"] == PRODUCT["name"]]
    assert len(found) == 1
    return dict(found[0])


def test_eaten_once_counts_and_leaves_no_stock(phone: TestClient) -> None:
    before = today(phone)["totals"]["kcal"]["value"]
    r = write(phone, "add_product", product=PRODUCT, purchased=SIXTY, eaten=EATEN)
    assert r.status_code == 200, r.text
    assert r.json()["day"]["totals"]["kcal"]["value"] == pytest.approx(before + 198)
    assert [x["code"] for x in r.json()["warnings"]] == []
    added = product(phone)
    assert (added["basis_quantity"], added["kcal"]) == (100, pytest.approx(330))
    assert (added["printed_basis_quantity"], added["source"]) == (30, "label")
    stock = {s["product_id"]: s["stock"] for s in phone.get(SNAPSHOT).json()["stock"]}
    assert stock.get(added["id"], 0) == 0


def test_a_retry_adds_it_once(phone: TestClient) -> None:
    first = write(phone, "add_product", product=PRODUCT, purchased=SIXTY, eaten=EATEN)
    again = write(phone, "add_product", product=PRODUCT, purchased=SIXTY, eaten=EATEN)
    assert again.json() == first.json()
    product(phone)


def test_only_to_the_catalog(phone: TestClient) -> None:
    r = write(phone, "add_product", product=PRODUCT | {"category": "occasional"})
    assert r.json()["day"] is None
    assert product(phone)["category"] == "occasional"


def test_eaten_yesterday(phone: TestClient) -> None:
    day = (w.TODAY - timedelta(1)).isoformat()
    r = write(phone, "add_product", product=PRODUCT, purchased=SIXTY, eaten=EATEN | {"day": day})
    assert r.json()["day"]["day"] == day


def test_a_refused_product_leaves_nothing(phone: TestClient, engine: sa.Engine) -> None:
    def rows() -> int:
        with engine.connect() as conn:
            return int(conn.execute(sa.select(sa.func.count()).select_from(t.product)).scalar_one())

    before = rows()
    impossible = write(phone, "add_product", product=PRODUCT | {"kcal": 990})
    assert impossible.json()["code"] == "out_of_range"
    packages = {"value": 1, "unit": "package"}
    no_size = write(phone, "add_product", product=PRODUCT, eaten=EATEN | {"quantity": packages})
    assert no_size.json()["code"] == "unit_not_convertible"
    assert rows() == before
