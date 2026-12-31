"""The user's rules of the diet plan (R9.68): what goes with what, what is bought, and how often.

They are written down here, translated from the user's words by a model or made by hand on the
phone, and kept by code: `domain/week.py` never proposes a meal that breaks one.
"""

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError

Kind = Literal[
    "needs", "apart", "same", "always", "home", "unused", "at_least", "at_most", "eat_out"
]
USES = ("always", "home", "unused")  # of one food, only one of them at a time
PAIRS = ("needs", "apart")
WINDOW = 7  # days: "at most twice a week" looks at any seven in a row
MAX_RULES = 100


class RuleFields(BaseModel):
    """needs: products only go with one of with_ids. apart: never in one meal. same: it does not
    matter which of product_ids. always, home, unused: bought when missing, used only while there
    is some, never planned. at_least, at_most: days a week. eat_out: weekdays and meals."""

    model_config = ConfigDict(extra="forbid")

    kind: Kind
    words: str = Field(max_length=80, description="What the user calls the food")
    product_ids: list[int] = Field(default=[], max_length=50)
    with_words: str = Field(default="", max_length=80)
    with_ids: list[int] = Field(default=[], max_length=50)
    times: int = Field(default=1, ge=1, le=7)
    weekdays: list[int] = Field(default=[], max_length=7, description="Monday is 0")
    meals: list[models.Meal] = Field(default=[], max_length=4)

    def whole(self) -> bool:
        """Nothing it needs to be a rule is missing."""
        if self.kind == "eat_out":
            return bool(self.weekdays and self.meals and set(self.weekdays) <= set(range(7)))
        if self.kind == "same":
            return len(set(self.product_ids)) > 1
        if self.kind in PAIRS:
            return bool(self.product_ids and self.with_ids) and not (
                set(self.product_ids) & set(self.with_ids)
            )
        return bool(self.product_ids)


class DietRule(RuleFields):
    id: int
    enabled: bool


@dataclass(frozen=True)
class Known:
    """Every version of a product, so that a rule outlives a new label."""

    latest: Mapping[int, int]
    versions: Mapping[int, frozenset[int]] = field(default_factory=dict)

    def all(self, ids: Collection[int]) -> frozenset[int]:
        found = (self.versions.get(self.latest.get(i, i), frozenset({i})) for i in ids)
        return frozenset[int]().union(*found)

    def now(self, ids: Collection[int]) -> list[int]:
        return sorted({self.latest.get(i, i) for i in ids})


def known(conn: sa.Connection) -> Known:
    p = t.product
    after = {r.id: r.superseded_by for r in conn.execute(sa.select(p.c.id, p.c.superseded_by))}
    latest = {}
    versions: dict[int, set[int]] = defaultdict(set)
    for pid in after:
        last = pid
        while after[last] is not None:
            last = after[last]
        latest[pid] = last
        versions[last].add(pid)
    return Known(latest, {k: frozenset(v) for k, v in versions.items()})


def rules_now(conn: sa.Connection) -> list[DietRule]:
    r = t.diet_rule
    rows = conn.execute(sa.select(r).where(r.c.removed_at.is_(None)).order_by(r.c.id)).all()
    names = known(conn)
    return [
        DietRule(
            id=x.id,
            kind=x.kind,
            words=x.words,
            product_ids=names.now(x.product_ids),
            with_words=x.with_words,
            with_ids=names.now(x.with_ids),
            times=x.times,
            weekdays=x.weekdays,
            meals=x.meals,
            enabled=x.enabled,
        )
        for x in rows
    ]


def save_rule(conn: sa.Connection, rule: RuleFields, now: datetime) -> None:
    if not rule.whole():
        raise DomainError("invalid_argument", f"a rule of {rule.kind} lacks something")
    names = known(conn)
    unknown = {*rule.product_ids, *rule.with_ids} - set(names.latest)
    if unknown:
        raise DomainError("not_found", f"no product {min(unknown)}")
    r, before = t.diet_rule, rules_now(conn)
    if rule.kind in USES:
        # The last word on a food is the one that counts.
        mine = set(names.now(rule.product_ids))
        for old in before:
            if old.kind not in USES or not mine & set(old.product_ids):
                continue
            left = [i for i in old.product_ids if i not in mine]
            values: dict[str, Any] = {"product_ids": left} if left else {"removed_at": now}
            conn.execute(sa.update(r).where(r.c.id == old.id).values(**values))
    elif any(
        o.model_dump(exclude={"id", "enabled", "words", "with_words"})
        == rule.model_dump(exclude={"words", "with_words"})
        and o.enabled
        for o in before
    ):
        return  # said twice
    if len(before) >= MAX_RULES:
        raise DomainError("invalid_argument", f"at most {MAX_RULES} rules")
    conn.execute(sa.insert(r).values(**rule.model_dump(), enabled=True))


def change_rule(
    conn: sa.Connection, rule_id: int, enabled: bool | None, remove: bool, now: datetime
) -> None:
    if (enabled is None) != remove:
        raise DomainError("invalid_argument", "a rule is switched or removed")
    r = t.diet_rule
    values: dict[str, Any] = {"removed_at": now} if remove else {"enabled": enabled}
    done = conn.execute(
        sa.update(r).where(r.c.id == rule_id, r.c.removed_at.is_(None)).values(**values)
    )
    if not done.rowcount:
        raise DomainError("not_found", f"no rule {rule_id}")


def times_met(
    conn: sa.Connection,
    products: Collection[int],
    today: date,
    last: date,
    planned: Collection[date],
) -> int:
    """On how many days of the seven up to `last` it was eaten or is planned, other than the ones
    being planned now."""
    first = last - timedelta(WINDOW - 1)
    e, p = t.intake_entry, t.plan_item
    met: set[date] = set()
    for table, since in ((e, first), (p, max(first, today))):  # a past plan proves nothing
        met |= set(
            conn.execute(
                sa.select(table.c.day).where(
                    table.c.day.between(since, last),
                    table.c.product_id.in_(products),
                    table.c.superseded_by.is_(None),
                    table.c.removed_at.is_(None),
                )
            ).scalars()
        )
    return len(met - set(planned))
