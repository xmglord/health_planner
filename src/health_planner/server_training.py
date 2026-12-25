"""The training tools (requirements §8.6), registered next to the diet's when they are on."""

from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated

import sqlalchemy as sa
from mcp.server.mcpserver import MCPServer
from pydantic import Field

from health_planner.api import training as api
from health_planner.service import training
from health_planner.service.writes import idempotent
from health_planner.tooling import KEY_DESCRIPTION, READ, WRITE, payload, refusals

DAY_DESCRIPTION = "Training day YYYY-MM-DD. Omit for the current one."

INSTRUCTIONS = (
    " Training: every load, repetition count and duration comes from propose_session, or from "
    "what the user stated as an override; never suggest a number of your own. Name loads by their "
    "parts. Show a proposal and save it only when the user accepts it. When an exercise carries a "
    "mark or is flagged exhausted, ask the user what to do. If you are not sure which exercise "
    "the user did, ask; never guess it."
)


def register(
    server: MCPServer,
    engine: sa.Engine,
    current_day: Callable[[], date],
    now: Callable[[], datetime],
) -> None:
    @server.tool(annotations=READ)
    @refusals
    def get_training_day(
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
    ) -> api.TrainingDay:
        """A day's training: the sessions planned with their sets and loads, what was done, the
        open holds, and the session the weekly pattern suggests."""
        with engine.connect() as conn:
            return training.get_training_day(conn, day or current_day())

    @server.tool(annotations=READ)
    @refusals
    def propose_session(
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
        session_type: Annotated[
            str | None, Field(description="Omit for the one the weekly pattern suggests")
        ] = None,
        unavailable: Annotated[
            list[str] | None, Field(description="Implements the user cannot use that day")
        ] = None,
        sore: Annotated[
            list[api.Region] | None, Field(description="Regions the user says hurt that day")
        ] = None,
        changes: Annotated[
            list[api.Change] | None, Field(description="Only what the user asked for")
        ] = None,
    ) -> api.Proposal:
        """Compute a strength session from the user's history: each exercise with its sets, its
        load, what the rule did and the last time. It plans nothing until save_session."""
        with engine.begin() as conn:
            return training.propose_session(
                conn,
                day or current_day(),
                session_type,
                unavailable or [],
                sore or [],
                changes or [],
                now(),
            )

    @server.tool(annotations=WRITE)
    @refusals
    def save_session(
        proposal_id: int,
        day: Annotated[date, Field(description="The proposal's day")],
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
    ) -> api.TrainingDay:
        """Store a proposal the user accepted. It replaces the pending session of the same type
        that day."""
        return idempotent(
            engine,
            "save_session",
            key,
            payload(proposal_id=proposal_id, day=day),
            api.TrainingDay,
            lambda conn: training.save_session(conn, day, proposal_id, now()),
        )

    @server.tool(annotations=WRITE)
    @refusals
    def log_session(
        exercises: list[api.ExerciseLog],
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
        others_as_prescribed: Annotated[
            bool,
            Field(
                description="Only when the user says the rest was done as planned; otherwise a "
                "planned exercise you leave out is stored as not done"
            ),
        ] = False,
        planned_session_id: Annotated[
            int | None, Field(description="When it was done on another day, or two were planned")
        ] = None,
        note: str | None = None,
    ) -> api.SessionDone:
        """Log a strength session the user did, set by set, as they told it. Returns each
        exercise against its plan and what the rules will ask next."""
        target_day = day or current_day()
        return idempotent(
            engine,
            "log_session",
            key,
            payload(
                exercises=exercises,
                day=day,
                others=others_as_prescribed,
                planned=planned_session_id,
                note=note,
            ),
            api.SessionDone,
            lambda conn: training.log_session(
                conn, target_day, exercises, others_as_prescribed, planned_session_id, note, now()
            ),
        )

    @server.tool(annotations=WRITE)
    @refusals
    def annotate_sets(
        session_id: int,
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        sets: Annotated[
            list[api.SetNote] | None,
            Field(description="All the notes of the session in one call, one per set"),
        ] = None,
        note: str | None = None,
    ) -> api.AnnotateResult:
        """Add RIR and notes to the sets of a session, or correct their repetitions or load.
        Notes that fit no set come back in not_placed: ask the user about them."""
        return idempotent(
            engine,
            "annotate_sets",
            key,
            payload(session_id=session_id, sets=sets or [], note=note),
            api.AnnotateResult,
            lambda conn: training.annotate_sets(conn, session_id, sets or [], note),
        )
