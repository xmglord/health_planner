"""Configuration from environment variables only (rule 3)."""

import os
from dataclasses import dataclass
from datetime import time
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Settings:
    database_url: str
    time_zone: ZoneInfo
    day_cutoff: time  # a write before it belongs to the previous diet day (I11)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.environ.get("DATABASE_URL", "sqlite:////data/health_planner.db"),
            time_zone=ZoneInfo(os.environ.get("TIME_ZONE", "America/Mexico_City")),
            day_cutoff=time.fromisoformat(os.environ.get("DAY_CUTOFF", "04:00")),
        )
