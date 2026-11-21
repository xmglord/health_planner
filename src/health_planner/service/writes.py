"""What every write tool shares (requirements §2.1): idempotency keys and the day state it returns.

A write runs in one transaction. Its `(tool, key)` is stored with a hash of the payload and the
result, so a retry returns the stored result and writes nothing (I9, R1.11); the same key with
another payload is `idempotency_conflict`. An error raises before anything is stored, so a refused
call can be retried with the same key once it is fixed.
"""

import hashlib
import json
from collections.abc import Callable
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError

KEY_MIN, KEY_MAX = 8, 64


def payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def idempotent[R: BaseModel](
    engine: sa.Engine,
    tool: str,
    key: str,
    payload: dict[str, Any],
    result_type: type[R],
    write: Callable[[sa.Connection], R],
) -> R:
    if not KEY_MIN <= len(key) <= KEY_MAX:
        raise DomainError("invalid_argument", f"key must be {KEY_MIN}-{KEY_MAX} characters")
    digest = payload_hash(payload)
    with engine.begin() as conn:
        stored = conn.execute(
            sa.select(t.idempotency_record.c.payload_hash, t.idempotency_record.c.result).where(
                t.idempotency_record.c.tool == tool, t.idempotency_record.c.key == key
            )
        ).one_or_none()
        if stored is not None:
            if stored.payload_hash != digest:
                raise DomainError(
                    "idempotency_conflict", f"key {key!r} was already used with another payload"
                )
            return result_type.model_validate(stored.result)
        result = write(conn)
        conn.execute(
            sa.insert(t.idempotency_record).values(
                tool=tool, key=key, payload_hash=digest, result=result.model_dump(mode="json")
            )
        )
        return result


def day_state(view: models.DayView) -> models.DayState:
    """The DayState part of a full view: what every write to a day returns (I2)."""
    fields = models.DayState.model_fields.keys()
    return models.DayState.model_validate({k: getattr(view, k) for k in fields})


def stock(conn: sa.Connection, product_id: int) -> float:
    """Stock on hand is the sum of movements, never stored (I7)."""
    return float(
        conn.execute(
            sa.select(sa.func.coalesce(sa.func.sum(t.inventory_movement.c.quantity), 0.0)).where(
                t.inventory_movement.c.product_id == product_id
            )
        ).scalar_one()
    )


def inserted_id(result: sa.CursorResult[Any]) -> int:
    key = result.inserted_primary_key
    if key is None:
        raise RuntimeError("the insert returned no primary key")
    return int(key[0])


def notice(code: models.WarningCode, message: str, **details: object) -> models.Notice:
    return models.Notice(code=code, message=message, details=details)
