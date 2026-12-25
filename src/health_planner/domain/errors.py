"""The closed set of error codes of docs/03-requirements.md, section 2.1."""

from typing import Literal

ErrorCode = Literal[
    "invalid_argument",
    "not_found",
    "product_not_confirmed",
    "unit_not_convertible",
    "out_of_range",
    "idempotency_conflict",
    "quantity_required",
    "low_confidence",
    "plan_changed",
    "label_unreadable",
    "budget_reached",
    "reader_unavailable",
    "garmin_unavailable",
]


class DomainError(Exception):
    """A refusal: nothing was written, and the tool result carries this code (R2.2)."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: ErrorCode = code
        self.message = message
