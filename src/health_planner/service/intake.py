"""log_intake and correct_entry (requirements §2.4; R1.7, R1.9, R2.5, R2.11, R2.12).

A product item writes an entry and a consumption movement in the product's unit, as sold (I7).
A free item writes only the entry: it has no stock. A correction never edits a row: it writes the
replacement, points the old entry at it, and reverses the old movement with a new one (I8, R2.5).
"""

import dataclasses
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import sqlalchemy as sa

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain import stock as stock_rules
from health_planner.domain.errors import DomainError
from health_planner.domain.totals import CORE_NUTRIENTS, ESTIMATED, FreeItem, item_values
from health_planner.domain.units import Quantity, convert, convert_measured_pieces
from health_planner.service.day_view import day_view, resolve_product, to_product
from health_planner.service.writes import day_state, inserted_id, notice, stock

MAX_KCAL_PER_100G = 900.0
MAX_MACRO_PER_100G = 100.0


@dataclass(frozen=True)
class Policy:
    confidence_threshold: float = 0.6  # R2.11; configurable, moves with the agent evaluation


@dataclass(frozen=True)
class Prepared:
    """One validated item, ready to insert: the entry's columns and its stock movement."""

    entry: dict[str, Any]
    product_id: int | None
    stock_quantity: float | None  # leaves stock, in the product's unit, as sold


def current_product(conn: sa.Connection, product_id: int) -> sa.Row[Any]:
    """The product a new write uses: the latest version of its correction chain."""
    row = conn.execute(sa.select(t.product).where(t.product.c.id == product_id)).one_or_none()
    if row is None:
        raise DomainError("not_found", f"product {product_id} does not exist")
    while row.superseded_by is not None:
        row = conn.execute(sa.select(t.product).where(t.product.c.id == row.superseded_by)).one()
    if row.retired_at is not None:
        raise DomainError("not_found", f"product {row.id} was taken out of the catalog")
    if row.status != "confirmed":
        raise DomainError(
            "product_not_confirmed", f"product {row.id} is proposed; confirm it first (R1.8)"
        )
    return row


def _check_confidence(
    provenance: str, confidence: float | None, policy: Policy, accept_low: bool, index: int
) -> None:
    if provenance not in ESTIMATED:
        return
    if confidence is None:
        raise DomainError("invalid_argument", f"item {index}: an estimate needs a confidence")
    if confidence < policy.confidence_threshold and not accept_low:
        raise DomainError(
            "low_confidence",
            f"item {index}: confidence {confidence:g} is below {policy.confidence_threshold:g}; "
            "ask for a photo or a detail, or set accept_low_confidence if the user says to keep it",
        )


def _check_free_density(nutrients: dict[str, float | None], mass_g: float, index: int) -> None:
    """Sane bounds per 100 g (rule 4), so a slipped digit cannot enter as an estimate."""
    for n in CORE_NUTRIENTS:
        value = nutrients.get(n)
        if value is None:
            continue
        per_100 = 100 * value / mass_g
        limit = MAX_KCAL_PER_100G if n == "kcal" else MAX_MACRO_PER_100G
        if per_100 > limit:
            raise DomainError(
                "out_of_range", f"item {index}: {n} is {per_100:.0f} per 100 g, above {limit:g}"
            )


def prepare(
    conn: sa.Connection,
    item: models.ItemIn,
    policy: Policy,
    accept_low: bool,
    index: int,
) -> Prepared:
    q = item.quantity
    if isinstance(item, models.FreeItemIn):
        _check_confidence(item.provenance, item.confidence, policy, accept_low, index)
        nutrients = item.nutrients.model_dump()
        free = FreeItem(Quantity(q.value, q.unit, q.state), item.provenance, nutrients)
        _, mass_g, _ = item_values(free)  # refuses pieces, packages and measured provenances
        _check_free_density(nutrients, mass_g, index)
        entry = {
            "free_item_name": item.name,
            "quantity": q.value,
            "unit": q.unit,
            "quantity_state": None,
            "provenance": item.provenance,
            "confidence": item.confidence,
            "free_kcal": nutrients["kcal"],
            "free_protein_g": nutrients["protein_g"],
            "free_fat_g": nutrients["fat_g"],
            "free_carbs_g": nutrients["carbs_g"],
            "price": item.price,
            "occasion": item.occasion,
        }
        return Prepared(entry, None, None)

    _check_confidence(item.provenance, item.confidence, policy, accept_low, index)
    product = current_product(conn, item.product_id)
    state = q.state or product.basis_state  # R1.16
    quantity = Quantity(q.value, q.unit, state)
    conversions = to_product(product).conversions
    try:
        conversion = (
            convert(conversions, quantity)
            if item.pieces is None
            else convert_measured_pieces(conversions, quantity, item.pieces)
        )
    except DomainError as error:
        raise DomainError(error.code, f"item {index} ({product.name}): {error.message}") from None
    entry = {
        "product_id": product.id,
        "quantity": q.value,
        "unit": q.unit,
        "quantity_state": state,
        "pieces": item.pieces,
        "provenance": item.provenance,
        "confidence": item.confidence,
        "occasion": item.occasion,
    }
    return Prepared(entry, product.id, conversion.stock_quantity)


def write_prepared(
    conn: sa.Connection, prepared: Prepared, day: date, meal: str, now: datetime
) -> int:
    entry_id = inserted_id(
        conn.execute(
            sa.insert(t.intake_entry).values(day=day, meal=meal, logged_at=now, **prepared.entry)
        )
    )
    if prepared.product_id is not None and prepared.stock_quantity is not None:
        taken = prepared.stock_quantity
        product = resolve_product(conn, prepared.product_id)
        move = stock_rules.eaten(
            to_product(product).conversions, stock(conn, prepared.product_id), taken
        )
        # The entry took what was eaten; a package that held more is said apart, on the same
        # entry, so that taking the entry back undoes both.
        for kind, quantity, note in (
            ("consumption", -taken, None),
            ("adjustment", move.movement + taken, "the package held more than it printed"),
        ):
            if quantity:
                conn.execute(
                    sa.insert(t.inventory_movement).values(
                        product_id=prepared.product_id,
                        kind=kind,
                        quantity=quantity,
                        occurred_at=now,
                        intake_entry_id=entry_id,
                        note=note,
                    )
                )
    return entry_id


def write_warnings(
    conn: sa.Connection, view: models.DayView, product_ids: set[int]
) -> list[models.Notice]:
    warnings = []
    if view.closed:
        warnings.append(notice("day_closed", f"{view.day} had been closed; its totals changed"))
    for product_id in sorted(product_ids):
        on_hand = stock(conn, product_id)
        if on_hand < 0:
            warnings.append(
                notice(
                    "negative_stock",
                    "stock is below zero: a purchase was not logged, or a recount is due",
                    product_id=product_id,
                    on_hand=on_hand,
                )
            )
    to_max = view.remaining.protein_g_to_max
    if to_max is not None and to_max < 0:
        warnings.append(
            notice("over_protein_max", "the day is above the protein ceiling", over_g=-to_max)
        )
    return warnings


def log_intake(
    conn: sa.Connection,
    day: date,
    meal: str,
    items: list[models.ItemIn],
    accept_low_confidence: bool,
    policy: Policy,
    now: datetime,
) -> models.LogResult:
    if not items:
        raise DomainError("invalid_argument", "items must not be empty")
    # Validate every item before writing any, so a refusal writes nothing (R2.2).
    prepared = [
        prepare(conn, item, policy, accept_low_confidence, i) for i, item in enumerate(items)
    ]
    written = [write_prepared(conn, p, day, meal, now) for p in prepared]
    view = day_view(conn, day)
    products = {p.product_id for p in prepared if p.product_id is not None}
    return models.LogResult(
        state=day_state(view),
        entries=[e for e in view.entries if e.id in set(written)],
        warnings=write_warnings(conn, view, products),
    )


def correct_entry(
    conn: sa.Connection,
    entry_id: int,
    replacement: models.ItemIn | None,
    remove: bool,
    accept_low_confidence: bool,
    policy: Policy,
    now: datetime,
) -> models.CorrectResult:
    if (replacement is None) == (not remove):
        raise DomainError("invalid_argument", "give either a replacement or remove: true")
    old = conn.execute(
        sa.select(t.intake_entry).where(t.intake_entry.c.id == entry_id)
    ).one_or_none()
    if old is None:
        raise DomainError("not_found", f"entry {entry_id} does not exist")
    if old.superseded_by is not None or old.removed_at is not None:
        raise DomainError(
            "invalid_argument", f"entry {entry_id} was already corrected; correct its successor"
        )

    prepared = None
    if replacement is not None:
        prepared = prepare(conn, replacement, policy, accept_low_confidence, 0)

    # Reverse the old consumption: a new movement, never an edit (R2.5).
    old_movement = conn.execute(
        sa.select(sa.func.sum(t.inventory_movement.c.quantity), t.inventory_movement.c.product_id)
        .where(t.inventory_movement.c.intake_entry_id == entry_id)
        .group_by(t.inventory_movement.c.product_id)
    ).all()
    for quantity, product_id in old_movement:
        if quantity:
            conn.execute(
                sa.insert(t.inventory_movement).values(
                    product_id=product_id,
                    kind="consumption",
                    quantity=-quantity,
                    occurred_at=now,
                    intake_entry_id=entry_id,
                    note=f"reverses entry {entry_id}",
                )
            )

    new_id = None
    if prepared is not None:
        if old.plan_item_id is not None:  # still the plan line it confirmed (2026-11-12's milk)
            prepared = dataclasses.replace(
                prepared, entry=prepared.entry | {"plan_item_id": old.plan_item_id}
            )
        new_id = write_prepared(conn, prepared, old.day, old.meal, now)
        conn.execute(
            sa.update(t.intake_entry)
            .where(t.intake_entry.c.id == entry_id)
            .values(superseded_by=new_id)
        )
    else:
        conn.execute(
            sa.update(t.intake_entry).where(t.intake_entry.c.id == entry_id).values(removed_at=now)
        )
        if old.plan_item_id is not None:  # not eaten after all, as a confirmation's `removed`
            conn.execute(
                sa.update(t.plan_item)
                .where(t.plan_item.c.id == old.plan_item_id)
                .values(removed_at=now)
            )

    view = day_view(conn, old.day)
    products = {pid for _, pid in old_movement}
    if prepared is not None and prepared.product_id is not None:
        products.add(prepared.product_id)
    return models.CorrectResult(
        state=day_state(view),
        new_entry=next((e for e in view.entries if e.id == new_id), None),
        superseded_entry_id=entry_id,
        warnings=write_warnings(conn, view, products),
    )
