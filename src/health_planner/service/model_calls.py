"""What every call to a model shares: its price, the month's limit and its record (ADR 0010, 0011).

One limit covers them all, and each call is recorded even when its answer was of no use, since it
is paid for all the same. What was sent or answered is never kept.
"""

import base64
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import anthropic
import sqlalchemy as sa
from pydantic import BaseModel, ValidationError

from health_planner.db import schema as t
from health_planner.domain.errors import DomainError

MAX_TOKENS = 4000
TIMEOUT_S = 25.0  # the phone gives up at 30, so there is no time to try twice
# USD per million tokens, input and output (platform.claude.com pricing, read 2026-12-25).
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-opus-5-6": (4.0, 20.0),
}


@dataclass(frozen=True)
class Usage:
    model: str
    input_tokens: int
    output_tokens: int

    @property
    def cost_usd(self) -> float:
        into, out = PRICES[self.model]
        return (self.input_tokens * into + self.output_tokens * out) / 1_000_000


class Claude:
    """One question, one answer in the shape asked for."""

    def __init__(self, api_key: str, model: str, client: anthropic.Anthropic | None = None) -> None:
        if model not in PRICES:
            raise ValueError(f"no price for {model}: its cost could not be limited")
        self.model = model
        self.client = client or anthropic.Anthropic(
            api_key=api_key, timeout=TIMEOUT_S, max_retries=0
        )

    def ask[T: BaseModel](
        self, content: list[anthropic.types.ContentBlockParam], answer: type[T]
    ) -> tuple[T | None, Usage]:
        """None when the answer is not usable. Raises what the SDK raises."""
        response = self.client.messages.create(
            model=self.model,
            max_tokens=MAX_TOKENS,
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": anthropic.transform_schema(answer)},
            },
            messages=[{"role": "user", "content": content}],
        )
        usage = Usage(self.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason != "end_turn":
            return None, usage
        text = "".join(block.text for block in response.content if block.type == "text")
        try:
            return answer.model_validate_json(text), usage
        except ValidationError:
            return None, usage

    def look[T: BaseModel](
        self, image: bytes, prompt: str, answer: type[T]
    ) -> tuple[T | None, Usage]:
        """The same about a photo, with what went wrong in the phone's own codes."""
        try:
            return self.ask(
                [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": base64.standard_b64encode(image).decode(),
                        },
                    },
                    {"type": "text", "text": prompt},
                ],
                answer,
            )
        except anthropic.BadRequestError as exc:
            if "credit" in exc.message:
                raise DomainError("reader_unavailable", "the reader has no credit left") from exc
            raise DomainError("label_unreadable", "the reader could not open the photo") from exc
        except anthropic.APIError as exc:
            raise DomainError("reader_unavailable", "the reader did not answer") from exc


class Meter:
    def __init__(
        self,
        engine: sa.Engine,
        monthly_usd: float,
        zone: ZoneInfo,
        now: Callable[[], datetime],
    ) -> None:
        self.engine, self.monthly_usd, self.zone, self.now = engine, monthly_usd, zone, now

    def spent(self) -> float:
        month = self.now().astimezone(self.zone).replace(day=1, hour=0, minute=0, second=0)
        c = t.model_call.c
        with self.engine.connect() as conn:
            total = conn.execute(
                sa.select(sa.func.coalesce(sa.func.sum(c.cost_usd), 0.0)).where(
                    c.called_at >= month.replace(microsecond=0)
                )
            )
            return float(total.scalar_one())

    def refuse_over_limit(self) -> None:
        if self.spent() >= self.monthly_usd:
            raise DomainError("budget_reached", "this month's limit for calling a model is spent")

    def record(self, purpose: str, usage: Usage) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                sa.insert(t.model_call).values(
                    called_at=self.now(),
                    purpose=purpose,
                    model=usage.model,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cost_usd=usage.cost_usd,
                )
            )
