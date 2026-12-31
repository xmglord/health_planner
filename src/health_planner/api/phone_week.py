"""Planning the week on the phone (requirements §9.7): calls that compute or ask a model, and write
nothing. The accepted week is a write like any other, `save_week` in `api/phone.py`."""

from collections.abc import Callable
from datetime import date

import sqlalchemy as sa
from pydantic import BaseModel

from health_planner.service import week, week_ideas


class PhoneWeek:
    def __init__(
        self, engine: sa.Engine, help_: week_ideas.WeekHelp, today: Callable[[], date]
    ) -> None:
        self.engine, self.help, self.today = engine, help_, today

    def answer(self, body: BaseModel) -> BaseModel:
        match body:
            case week.ProposeWeek():
                with self.engine.connect() as conn:
                    return week.propose_week(conn, body, self.today())
            case week.FillDay():
                with self.engine.connect() as conn:
                    return week.fill_day(conn, body.day, self.today())
            case week.MealOptions():
                with self.engine.connect() as conn:
                    return week.meal_options(conn, body, self.today())
            case week_ideas.ReadRule():
                return self.help.read_rule(body)
            case week_ideas.ReadNote():
                return self.help.read_note(body)
            case week_ideas.Idea():
                return self.help.ideas(body, self.today())
        raise AssertionError(f"no handler for {type(body).__name__}")


CALLS: dict[str, type[BaseModel]] = {
    "propose": week.ProposeWeek,
    "fill": week.FillDay,
    "note": week_ideas.ReadNote,
    "idea": week_ideas.Idea,
    "options": week.MealOptions,
    "rule": week_ideas.ReadRule,
}
RESULTS: dict[str, type[BaseModel]] = {
    "propose": week.ProposedWeek,
    "fill": week.FilledDay,
    "note": week_ideas.NoteAnswer,
    "idea": week_ideas.Ideas,
    "options": week.Options,
    "rule": week_ideas.RuleReading,
}
