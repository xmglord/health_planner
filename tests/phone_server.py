"""The real server over the phone's invented fortnight, for the app's end-to-end test and the
emulator.

    sh scripts/phone_e2e.sh
    sh scripts/emulator.sh start

It listens only inside the test's own network. The sign-in is seeded, since a browser and Google
cannot take part: an expired access token and a refresh token, so the app has to refresh first.
"""

import os
import time
from dataclasses import replace
from datetime import datetime, timedelta

import sqlalchemy as sa
import uvicorn
from alembic import command
from alembic.config import Config

from health_planner.app import build_app
from health_planner.auth import android
from health_planner.auth.provider import token_hash
from health_planner.config import AuthSettings
from health_planner.db import schema as t
from health_planner.db.engine import create_engine
from health_planner.service.labels import Printed, Transcription
from health_planner.service.model_calls import Usage
from tests import phone_world
from tests.fake_dishes import FixedDishes
from tests.fake_trainer import FixedTrainer
from tests.fake_watch import DoneWatch, recorded
from tests.fake_week import FixedHelper


class Reader:
    """Reads the same invented label in every photo: no model is called."""

    def read(self, image: bytes) -> tuple[Transcription | None, Usage]:
        figures = {"basis": 30.0, "kcal": 99.0, "protein_g": 1.5, "fat_g": 0.0, "carbs_g": 23.4}
        printed = [Printed.model_validate({"field": k, "value": v}) for k, v in figures.items()]
        return (
            Transcription(is_label=True, name="Fruit gummies", brand="", unit="g", figures=printed),
            Usage("claude-haiku-5-5", 4000, 1000),
        )


def main() -> None:
    url = os.environ["DATABASE_URL"]
    command.upgrade(Config(str(phone_world.ROOT / "alembic.ini")), "head")
    engine = create_engine(url)
    phone_world.seed(engine)
    auth = AuthSettings(
        public_url=os.environ["PUBLIC_URL"],
        owner_email="owner@example.test",
        google_client_id="unused",
        google_client_secret="unused",  # noqa: S106 - no sign-in happens here
        android_cert_sha256=("AA",),
    )
    now = int(time.time())
    with engine.begin() as conn:
        for token, kind, expires in (
            ("e2e-access", "access", now - 10),
            ("e2e-refresh", "refresh", now + 3600),
        ):
            conn.execute(
                sa.insert(t.oauth_token).values(
                    token_hash=token_hash(token),
                    kind=kind,
                    client_id=android.client_id(auth),
                    scopes=["health"],
                    resource=auth.resource,
                    family="e2e",
                    expires_at=expires,
                )
            )
    settings = replace(phone_world.SETTINGS, auth=auth)
    started = time.monotonic()

    def running() -> datetime:
        """The invented afternoon, going by: the emulator's own clock does not stand still."""
        return phone_world.NOW + timedelta(seconds=time.monotonic() - started)

    clock = running if os.environ.get("CLOCK_RUNS") else lambda: phone_world.NOW
    watch = DoneWatch()
    yesterday = phone_world.TODAY - timedelta(1)
    watch.recorded = [
        recorded(80, yesterday),
        recorded(81, yesterday, hour=18),
        recorded(5005, yesterday, "run", 19),
    ]
    app = build_app(
        settings,
        engine,
        now=clock,
        label_reader=Reader(),
        week_helper=FixedHelper(),
        dish_reader=FixedDishes(),
        trainer=FixedTrainer(),
        watch=watch,
    )
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")  # noqa: S104 - in a container


if __name__ == "__main__":
    main()
