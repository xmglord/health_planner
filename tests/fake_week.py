"""The model that helps with the week, played by fixed answers: no model is called in a test."""

import re
from datetime import date

from health_planner.service.model_calls import Usage
from health_planner.service.week_ideas import IdeaAnswer, NoteAnswer, NoteRule, RuleAnswer

USAGE = Usage("claude-haiku-5-5", 3000, 400)


class FixedHelper:
    """Reads the same note whatever it says: a burger once, the first day's lunch out, no yogurt,
    and something it could not place. Its ideas are the first foods of the catalog it is given."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.rules: list[NoteRule] | None = None
        self.meals: list[list[int]] | None = None
        self.not_found: list[str] = []
        self.said: RuleAnswer | None = None

    def note(self, prompt: str) -> tuple[NoteAnswer | None, Usage]:
        self.prompts.append(prompt)
        first = date.fromisoformat(re.findall(r"<days>\n(\S+)", prompt)[0])
        rules = self.rules or [
            _rule("want", "burger", product_ids=_named(prompt, "burger patty")),
            _rule("eat_out", "lunch out", days=[first], meals=["lunch"]),
            _rule("avoid", "yogurt", product_ids=_named(prompt, "yogurt")),
        ]
        return NoteAnswer(rules=rules, not_understood=["something light"]), USAGE

    def ideas(self, prompt: str) -> tuple[IdeaAnswer | None, Usage]:
        self.prompts.append(prompt)
        ids = [int(x) for x in re.findall(r"^(\d+) .*in the pantry", prompt, re.M)]
        return IdeaAnswer(meals=self.meals or [ids[:2], ids[1:4]], not_found=self.not_found), USAGE

    def rule(self, prompt: str) -> tuple[RuleAnswer | None, Usage]:
        """The bun only with the burger, and something it could not place."""
        fields: dict[str, object] = {"times": 1, "weekdays": [], "meals": []}
        self.prompts.append(prompt)
        said = self.said or RuleAnswer.model_validate(
            {
                "rules": [
                    fields
                    | {
                        "kind": "needs",
                        "words": "bun",
                        "product_ids": _named(prompt, "bun"),
                        "with_words": "burger",
                        "with_ids": _named(prompt, "burger patty"),
                    }
                ],
                "not_understood": ["nothing sad"],
            }
        )
        return said, USAGE


def _named(prompt: str, text: str) -> list[int]:
    return [int(x) for x in re.findall(rf"^(\d+) .*{text}", prompt, re.M | re.I)]


def _rule(kind: str, words: str, **fields: object) -> NoteRule:
    empty: dict[str, object] = {
        "days": [],
        "meals": [],
        "day_type": None,
        "product_ids": [],
        "times": 1,
    }
    return NoteRule.model_validate({"kind": kind, "words": words} | empty | fields)
