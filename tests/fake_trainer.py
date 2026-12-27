"""The model that adapts a session, played by fixed answers: no model is called in a test."""

from health_planner.service.adapt import AdaptAnswer, ModelChange
from health_planner.service.model_calls import Usage

USAGE = Usage("claude-haiku-5-5", 1500, 200)


def change(
    exercise: str, replacement: str | None, reason: str = "It rests the elbow."
) -> ModelChange:
    return ModelChange(
        exercise=exercise,
        action="replace" if replacement else "drop",
        replacement=replacement,
        reason=reason,
    )


class FixedTrainer:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.answer: AdaptAnswer | None = AdaptAnswer(
            changes=[
                change("Ring row", "Feet-up row"),
                change("Diamond push-up → Push-up", None, "Nothing else here spares the wrist."),
            ],
            sore=[],
            see_someone=False,
        )

    def adapt(self, prompt: str) -> tuple[AdaptAnswer | None, Usage]:
        self.prompts.append(prompt)
        return self.answer, USAGE
