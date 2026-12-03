"""get_inventory, record_purchase, recount, record_stock_out and get_shopping_list
(requirements §2.2, §2.6; R1.3-R1.5, R2.7; I7).

Stock is never typed or stored: every write here is one movement, and stock is the sum of a
product's movements, in its unit, as sold. A product must be confirmed to be bought (R1.8).
"""

from datetime import date, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain import stock as rules
from health_planner.domain.errors import DomainError
from health_planner.domain.units import Quantity, round_half_up
from health_planner.service.day_view import resolve_product, to_product
from health_planner.service.intake import current_product
from health_planner.service.plan import pending_lines
from health_planner.service.writes import inserted_id, notice, stock

MAX_LIST_DAYS = 31


def _latest(conn: sa.Connection, product_id: int) -> int:
    """The end of a product's correction chain, whatever the reasons along it."""
    while True:
        nxt = conn.execute(
            sa.select(t.product.c.superseded_by).where(t.product.c.id == product_id)
        ).scalar_one()
        if nxt is None:
            return product_id
        product_id = nxt


def measured_piece_weight(
    conn: sa.Connection, product_id: int
) -> models.MeasuredPieceWeight | None:
    """Grams over pieces of the live entries logged with both, across the product's corrections
    (R2.19). Reported only: a new piece weight is a correction the user confirms, because it
    changes past days logged in pieces and every plan in pieces."""
    e = t.intake_entry
    rows = conn.execute(
        sa.select(e.c.product_id, e.c.quantity, e.c.pieces).where(
            e.c.pieces.is_not(None),
            e.c.unit == "g",
            e.c.superseded_by.is_(None),
            e.c.removed_at.is_(None),
        )
    ).all()
    latest: dict[int, int] = {}
    grams = pieces = 0.0
    entries = 0
    for pid, quantity, count in rows:
        if pid not in latest:
            latest[pid] = _latest(conn, pid)
        if latest[pid] == product_id:
            grams, pieces, entries = grams + quantity, pieces + count, entries + 1
    if not entries:
        return None
    return models.MeasuredPieceWeight(
        grams_per_piece=round_half_up(grams / pieces, 0.1), pieces=pieces, entries=entries
    )


def level(conn: sa.Connection, product: sa.Row[Any]) -> models.StockLevel:
    view = rules.stock_view(to_product(product).conversions, stock(conn, product.id))
    return models.StockLevel(
        product_id=product.id,
        name=product.name,
        unit=product.unit,
        stock=view.stock,
        pieces=view.pieces,
        packages=view.packages,
        piece_weight_g=product.piece_weight_g,
        measured_piece_weight=(
            measured_piece_weight(conn, product.id) if product.unit == "piece" else None
        ),
    )


def get_inventory(conn: sa.Connection, product_ids: list[int] | None) -> models.InventoryResult:
    if product_ids:
        rows = []
        for pid in product_ids:
            row = conn.execute(sa.select(t.product).where(t.product.c.id == pid)).one_or_none()
            if row is None:
                raise DomainError("not_found", f"product {pid} does not exist")
            rows.append(row)
    else:  # every product that has ever moved
        moved = sa.select(t.inventory_movement.c.product_id).distinct()
        rows = list(
            conn.execute(
                sa.select(t.product).where(t.product.c.id.in_(moved)).order_by(t.product.c.name)
            ).all()
        )
    return models.InventoryResult(products=[level(conn, r) for r in rows])


def _q(q: models.QuantityIn) -> Quantity:
    return Quantity(q.value, q.unit, q.state)


def _write(
    conn: sa.Connection,
    product: sa.Row[Any],
    kind: str,
    move: rules.Move,
    now: datetime,
    warnings: list[models.Notice],
) -> models.MovementResult:
    movement_id = inserted_id(
        conn.execute(
            sa.insert(t.inventory_movement).values(
                product_id=product.id, kind=kind, quantity=move.movement, occurred_at=now
            )
        )
    )
    if "negative_stock" in move.warnings:
        warnings.append(
            notice(
                "negative_stock",
                "stock is below zero: a purchase was not logged, or a recount is due",
                on_hand=move.after.stock,
            )
        )
    return models.MovementResult(
        movement_id=movement_id,
        kind=kind,
        quantity=move.movement,
        stock=level(conn, product),
        warnings=warnings,
    )


def record_purchase(
    conn: sa.Connection,
    product_id: int,
    quantity: models.QuantityIn,
    stated_total: models.QuantityIn | None,
    now: datetime,
) -> models.MovementResult:
    product = current_product(conn, product_id)
    conversions = to_product(product).conversions
    on_hand = stock(conn, product.id)
    move = rules.purchase(
        conversions, on_hand, _q(quantity), _q(stated_total) if stated_total else None
    )
    warnings = []
    if "stated_total_mismatch" in move.warnings and stated_total is not None:
        warnings.append(
            notice(
                "stated_total_mismatch",
                "the total the user stated does not match the computed stock; ask which is "
                "right, and recount if the count is",
                computed=move.after.stock,
                stated=stated_total.model_dump(),
            )
        )
    return _write(conn, product, "purchase", move, now, warnings)


def recount(
    conn: sa.Connection, product_id: int, counted: models.QuantityIn, now: datetime
) -> models.MovementResult:
    product = current_product(conn, product_id)
    on_hand = stock(conn, product.id)
    move = rules.recount(to_product(product).conversions, on_hand, _q(counted))
    warnings = []
    if "recount_difference" in move.warnings:
        warnings.append(
            notice(
                "recount_difference",
                "the count differs from the computed stock by more than 1 piece or 10%: a log "
                "may be missing, or the count is off",
                computed=on_hand,
                counted=move.after.stock,
                difference=move.movement,
            )
        )
    return _write(conn, product, "adjustment", move, now, warnings)


def record_stock_out(
    conn: sa.Connection,
    product_id: int,
    quantity: models.QuantityIn | None,
    reason: str,
    now: datetime,
) -> models.MovementResult:
    product = current_product(conn, product_id)
    on_hand = stock(conn, product.id)
    move = rules.stock_out(
        to_product(product).conversions, on_hand, _q(quantity) if quantity else None
    )
    return _write(conn, product, reason, move, now, [])


def get_shopping_list(
    conn: sa.Connection, from_day: date, to_day: date
) -> models.ShoppingListResult:
    if to_day < from_day:
        raise DomainError("invalid_argument", "to_day comes before from_day")
    if (to_day - from_day).days >= MAX_LIST_DAYS:
        raise DomainError("invalid_argument", f"at most {MAX_LIST_DAYS} days at a time")
    needed: dict[int | str, float] = {}
    products: dict[int, sa.Row[Any]] = {}
    day = from_day
    while day <= to_day:
        for line in pending_lines(conn, day):
            if line.product_id is None:
                continue  # placeholders carry no numbers
            product = resolve_product(conn, line.product_id)
            products[product.id] = product
            amount = rules.as_stock(
                to_product(product).conversions, Quantity(line.quantity, line.unit, None)
            )
            needed[product.id] = needed.get(product.id, 0.0) + amount
        day += timedelta(days=1)
    rows = rules.shopping_list(
        needed,
        {pid: stock(conn, pid) for pid in products},
        {pid: p.package_quantity for pid, p in products.items()},
    )
    items = []
    for r in rows:
        product = products[int(r.key)]
        items.append(
            models.ShoppingItem(
                product_id=product.id,
                name=product.name,
                unit=product.unit,
                planned=r.planned,
                on_hand=r.on_hand,
                short=r.short,
                packages_to_buy=r.packages_to_buy,
            )
        )
    return models.ShoppingListResult(from_day=from_day, to_day=to_day, items=items)
