"""search_products, propose_product and confirm_product (requirements §2.2, §2.5; R1.8, R1.17,
R2.13, R2.14, R4.9, R4.10).

A label number the model transcribed reaches the catalog only through a proposal the user
confirms (I6). A correction states its reason, because the reasons need opposite handling: a
transcription error or a missing value fixes history, so past entries resolve to the new values;
a changed label keeps history, and only stock, pending plans and templates move to the new
product.
"""

import unicodedata
from datetime import date, datetime
from typing import Any

import sqlalchemy as sa

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.db.schema import NUTRIENT_COLUMNS
from health_planner.domain.errors import DomainError
from health_planner.domain.label_check import MAX_PER_100, LabelCheck, label_check
from health_planner.domain.units import Quantity, convert
from health_planner.service.day_view import resolve_product, to_product
from health_planner.service.intake import current_product
from health_planner.service.writes import inserted_id, notice, stock

FIXES_HISTORY = ("transcription_error", "missing_value")
FIELDS = tuple(models.ProductFields.model_fields)


def product_out(row: sa.Row[Any]) -> models.ProductOut:
    return models.ProductOut.model_validate(
        {f: getattr(row, f) for f in (*FIELDS, *models.ProductOut.model_fields.keys() - FIELDS)}
    )


def _fold(text: str) -> str:
    """Case- and accent-insensitive form: 'Plátano' and 'platano' match."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _score(query: str, name: str, brand: str) -> int | None:
    """Higher is better; None when some word of the query is missing from name and brand."""
    words = query.split()
    haystack = f"{name} {brand}"
    if not words or any(w not in haystack for w in words):
        return None
    score = 0
    if name == query:
        score += 100
    if name.startswith(query):
        score += 50
    name_words = name.split()
    score += sum(10 for w in words if any(nw.startswith(w) for nw in name_words))
    return score


def search_products(
    conn: sa.Connection, query: str, limit: int, include_one_off: bool, include_proposed: bool
) -> models.SearchResult:
    folded = _fold(query).strip()
    if not folded:
        raise DomainError("invalid_argument", "query must not be empty")
    rows = conn.execute(
        sa.select(t.product).where(
            t.product.c.superseded_by.is_(None), t.product.c.retired_at.is_(None)
        )
    ).all()
    ranked = []
    for row in rows:
        if row.category == "one_off" and not include_one_off:
            continue
        if row.status == "proposed" and not include_proposed:
            continue
        score = _score(folded, _fold(row.name), _fold(row.brand or ""))
        if score is not None:
            ranked.append((-score, len(row.name), row.name, row.id, row))
    ranked.sort(key=lambda r: r[:4])
    return models.SearchResult(matches=[product_out(r[-1]) for r in ranked[:limit]])


def _basis_mass(fields: models.ProductFields) -> float:
    """The basis in grams, to check nutrients per 100 g against the sane bounds (rule 4)."""
    if fields.basis_unit == "g":
        return fields.basis_quantity
    if fields.basis_unit == "ml":
        return fields.basis_quantity * (fields.density_g_per_ml or 1.0)
    if fields.piece_weight_g is None:
        raise DomainError("invalid_argument", "a piece basis needs piece_weight_g (R4.9)")
    return fields.basis_quantity * fields.piece_weight_g


def _per_100(fields: models.ProductFields) -> tuple[models.ProductFields, dict[str, Any]]:
    """A label on a g or ml basis other than 100, rescaled to 100 by code, never by the model
    (R4.12, decided 2026-11-28), with the printed basis kept. A basis in pieces stays."""
    if fields.basis_unit == "piece" or fields.basis_quantity == 100:
        return fields, {"printed_basis_quantity": None, "printed_basis_unit": None}
    factor = 100 / fields.basis_quantity
    scaled: dict[str, Any] = {
        n: getattr(fields, n) * factor for n in NUTRIENT_COLUMNS if getattr(fields, n) is not None
    }
    printed = {
        "printed_basis_quantity": fields.basis_quantity,
        "printed_basis_unit": fields.basis_unit,
    }
    return fields.model_copy(update=scaled | {"basis_quantity": 100.0}), printed


def _check_fields(fields: models.ProductFields) -> None:
    if "piece" in (fields.unit, fields.basis_unit) and fields.piece_weight_g is None:
        raise DomainError(
            "invalid_argument", "a product counted in pieces needs piece_weight_g (R4.9)"
        )
    if over := _checked(fields).over:
        limits = ", ".join(f"{n} above {MAX_PER_100[n]:g}" for n in over)
        raise DomainError("out_of_range", f"per 100 g: {limits}; check the label")


def _checked(fields: models.ProductFields) -> LabelCheck:
    return label_check(_basis_mass(fields), {n: getattr(fields, n) for n in MAX_PER_100})


def _macro_warning(fields: models.ProductFields) -> list[models.Notice]:
    """A common transcription error: energy that the macros cannot explain (§2.1)."""
    check = _checked(fields)
    if not check.mismatch:
        return []
    return [
        notice(
            "macro_energy_mismatch",
            "the energy differs by more than 15% from 4·protein + 4·carbs + 9·fat; "
            "check the label before confirming",
            kcal=fields.kcal,
            from_macros=check.energy_from_macros,
        )
    ]


def propose_product(
    conn: sa.Connection,
    fields: models.ProductFields,
    source: str,
    source_detail: str | None,
    supersedes: int | None,
    reason: str | None,
) -> models.ProposeResult:
    _check_fields(fields)
    fields, printed = _per_100(fields)
    if (supersedes is None) != (reason is None):
        raise DomainError("invalid_argument", "a correction needs both supersedes and reason")
    if supersedes is not None:
        old = conn.execute(sa.select(t.product).where(t.product.c.id == supersedes)).one_or_none()
        if old is None:
            raise DomainError("not_found", f"product {supersedes} does not exist")
        if old.status != "confirmed" or old.superseded_by is not None:
            raise DomainError(
                "invalid_argument", f"product {supersedes} is not a current confirmed product"
            )
        if reason == "recategorized":
            changed = [
                f for f in FIELDS if f != "category" and getattr(fields, f) != getattr(old, f)
            ]
            if changed:
                raise DomainError(
                    "invalid_argument",
                    f"recategorized changes only the category; these differ: {', '.join(changed)}",
                )
    new_id = inserted_id(
        conn.execute(
            sa.insert(t.product).values(
                **fields.model_dump(),
                **printed,
                source=source,
                source_detail=source_detail,
                status="proposed",
                corrects_id=supersedes,
                correction_reason=reason,
            )
        )
    )
    row = conn.execute(sa.select(t.product).where(t.product.c.id == new_id)).one()
    return models.ProposeResult(
        product=product_out(row),
        supersedes=supersedes,
        reason=reason,  # type: ignore[arg-type]
        warnings=_macro_warning(fields),
    )


def _days_resolving_to(conn: sa.Connection, product_id: int) -> list[date]:
    """Days with a live entry whose product now resolves to `product_id` (R2.13)."""
    live = conn.execute(
        sa.select(t.intake_entry.c.day, t.intake_entry.c.product_id)
        .where(
            t.intake_entry.c.product_id.is_not(None),
            t.intake_entry.c.superseded_by.is_(None),
            t.intake_entry.c.removed_at.is_(None),
        )
        .distinct()
    ).all()
    resolved: dict[int, int] = {}
    days = set()
    for day, pid in live:
        if pid not in resolved:
            resolved[pid] = resolve_product(conn, pid).id
        if resolved[pid] == product_id and pid != product_id:
            days.add(day)
    return sorted(days)


def _move_stock(conn: sa.Connection, old: sa.Row[Any], new: sa.Row[Any], now: datetime) -> None:
    on_hand = stock(conn, old.id)
    if not on_hand:
        return
    moved = on_hand
    if old.unit != new.unit:  # through grams, e.g. a new package counted differently
        mass = convert(to_product(old).conversions, Quantity(abs(on_hand), old.unit, "as_sold"))
        grams = mass.mass_g
        moved = convert(to_product(new).conversions, Quantity(grams, "g", "as_sold")).stock_quantity
        moved = moved if on_hand > 0 else -moved
    note = f"corrected ({new.correction_reason}): product {old.id} superseded by {new.id}"
    conn.execute(
        sa.insert(t.inventory_movement).values(
            product_id=old.id, kind="adjustment", quantity=-on_hand, occurred_at=now, note=note
        )
    )
    conn.execute(
        sa.insert(t.inventory_movement).values(
            product_id=new.id, kind="adjustment", quantity=moved, occurred_at=now, note=note
        )
    )


def _move_plans(conn: sa.Connection, old_id: int, new_id: int, today: date) -> None:
    """Pending plan items from today on, and active template items, move to the new product."""
    confirmed = sa.select(t.intake_entry.c.plan_item_id).where(
        t.intake_entry.c.plan_item_id.is_not(None),
        t.intake_entry.c.superseded_by.is_(None),
        t.intake_entry.c.removed_at.is_(None),
    )
    for table, extra in (
        (t.plan_item, [t.plan_item.c.day >= today, t.plan_item.c.id.not_in(confirmed)]),
        (t.plan_template_item, []),
    ):
        rows = conn.execute(
            sa.select(table).where(
                table.c.product_id == old_id,
                table.c.superseded_by.is_(None),
                table.c.removed_at.is_(None),
                *extra,
            )
        ).all()
        for row in rows:
            values = {c: getattr(row, c) for c in row._fields if c not in ("id", "created_at")} | {
                "product_id": new_id
            }
            new_row = inserted_id(conn.execute(sa.insert(table).values(**values)))
            conn.execute(sa.update(table).where(table.c.id == row.id).values(superseded_by=new_row))


def confirm_product(
    conn: sa.Connection, product_id: int, today: date, now: datetime
) -> models.ConfirmResult:
    row = conn.execute(sa.select(t.product).where(t.product.c.id == product_id)).one_or_none()
    if row is None:
        raise DomainError("not_found", f"product {product_id} does not exist")
    if row.status == "confirmed":
        return models.ConfirmResult(
            product=product_out(row), superseded_product_id=None, days_changed=[]
        )
    days_changed: list[date] = []
    if row.corrects_id is not None:
        old = conn.execute(sa.select(t.product).where(t.product.c.id == row.corrects_id)).one()
        if old.superseded_by is not None:
            raise DomainError(
                "invalid_argument",
                f"product {old.id} was already corrected by {old.superseded_by}; propose again",
            )
    conn.execute(
        sa.update(t.product).where(t.product.c.id == product_id).values(status="confirmed")
    )
    if row.corrects_id is not None:
        conn.execute(
            sa.update(t.product)
            .where(t.product.c.id == row.corrects_id)
            .values(superseded_by=product_id, supersede_reason=row.correction_reason)
        )
        new = conn.execute(sa.select(t.product).where(t.product.c.id == product_id)).one()
        if row.correction_reason in FIXES_HISTORY:  # history resolves to the corrected row
            days_changed = _days_resolving_to(conn, product_id)
        # Whatever the reason, what is on hand and what is planned is the corrected product: a
        # cut taken for a New York was a rib eye all along (2026-10-31), and stock left on the
        # old row would read as a negative stock on the new one.
        _move_stock(conn, old, new, now)
        _move_plans(conn, old.id, product_id, today)
    final = conn.execute(sa.select(t.product).where(t.product.c.id == product_id)).one()
    return models.ConfirmResult(
        product=product_out(final),
        superseded_product_id=row.corrects_id,
        days_changed=days_changed,
    )


# retire_product -------------------------------------------------------------------------------


def retire_product(conn: sa.Connection, product_id: int, today: date, now: datetime) -> None:
    """Out of the catalog and the pantry (R9.50). What was eaten of it keeps its figures, and
    what is still planned has to be changed first, so that no plan loses a food in silence."""
    product = current_product(conn, product_id)
    p, e = t.plan_item, t.intake_entry
    confirmed = sa.select(e.c.plan_item_id).where(
        e.c.plan_item_id.is_not(None), e.c.superseded_by.is_(None), e.c.removed_at.is_(None)
    )
    planned = conn.execute(
        sa.select(p.c.day)
        .where(
            p.c.product_id == product.id,
            p.c.day >= today,
            p.c.superseded_by.is_(None),
            p.c.removed_at.is_(None),
            p.c.id.not_in(confirmed),
        )
        .order_by(p.c.day)
        .limit(1)
    ).scalar_one_or_none()
    if planned is not None:
        raise DomainError("invalid_argument", f"{product.name} is planned for {planned}")
    left = stock(conn, product.id)
    if left:
        conn.execute(
            sa.insert(t.inventory_movement).values(
                product_id=product.id,
                kind="adjustment",
                quantity=-left,
                occurred_at=now,
                note="out of the catalog",
            )
        )
    conn.execute(sa.update(t.product).where(t.product.c.id == product.id).values(retired_at=now))
