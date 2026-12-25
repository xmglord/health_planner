"""Configuration from environment variables only (rule 3)."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import time
from typing import Any
from zoneinfo import ZoneInfo

from health_planner.auth.cimd import load_pinned_documents


@dataclass(frozen=True)
class AuthSettings:
    """ADR 0005 and requirements R5.1-R5.9."""

    public_url: str  # the issuer; the connector is public_url + "/mcp"
    owner_email: str
    google_client_id: str
    google_client_secret: str
    # Allowlisted client ID -> its pinned metadata document (ADR 0005, amended 2026-11-20).
    cimd_documents: Mapping[str, Any] = field(default_factory=load_pinned_documents)
    google_authorization_endpoint: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_token_endpoint: str = "https://oauth2.googleapis.com/token"  # noqa: S105 - a URL
    # SHA-256 of the phone app's signing certificates; empty means no phone client (ADR 0009).
    android_cert_sha256: tuple[str, ...] = ()
    access_token_ttl_s: int = 3600
    refresh_token_idle_s: int = 30 * 24 * 3600

    @property
    def resource(self) -> str:
        return f"{self.public_url}/mcp"

    @classmethod
    def from_env(cls) -> "AuthSettings":
        return cls(
            public_url=os.environ["PUBLIC_URL"].rstrip("/"),
            owner_email=os.environ["OWNER_EMAIL"].strip().lower(),
            google_client_id=os.environ["GOOGLE_CLIENT_ID"],
            google_client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
            android_cert_sha256=tuple(
                x.strip().upper()
                for x in os.environ.get("ANDROID_CERT_SHA256", "").split(",")
                if x.strip()
            ),
        )


def _words(text: str) -> tuple[str, str, str]:
    left, right, segment = (w.strip() for w in text.split(","))
    return left, right, segment


@dataclass(frozen=True)
class Settings:
    database_url: str
    time_zone: ZoneInfo
    day_cutoff: time  # a write before it belongs to the previous diet day (I11)
    auth: AuthSettings | None = field(default=None)
    confidence_threshold: float = 0.6  # an estimate below it is refused unless kept (R2.11)
    usual_weigh_in_condition: str = "morning, after waking"  # stated only when different (§2.7)
    # Reading labels from a photo (ADR 0010). Without a key the phone types them by hand.
    anthropic_api_key: str | None = field(default=None, repr=False)
    label_model: str = "claude-haiku-5-5"
    label_monthly_usd: float = 5.0
    # Off until the program is loaded and reviewed, so the diet's chat sees only its own tools.
    training_tools: bool = False
    # The watch (ADR 0008): where the tokens of the backend's own login are kept. None: no Garmin.
    garmin_tokens: str | None = None
    # The words on the watch's steps, in the user's language.
    watch_words: tuple[str, str, str] = ("left", "right", "segment")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.environ.get("DATABASE_URL", "sqlite:////data/health_planner.db"),
            time_zone=ZoneInfo(os.environ.get("TIME_ZONE", "America/Mexico_City")),
            day_cutoff=time.fromisoformat(os.environ.get("DAY_CUTOFF", "04:00")),
            auth=AuthSettings.from_env(),
            confidence_threshold=float(os.environ.get("CONFIDENCE_THRESHOLD", "0.6")),
            usual_weigh_in_condition=os.environ.get(
                "USUAL_WEIGH_IN_CONDITION", "morning, after waking"
            ),
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY") or None,
            label_model=os.environ.get("LABEL_MODEL", "claude-haiku-5-5"),
            label_monthly_usd=float(os.environ.get("LABEL_MONTHLY_USD", "5")),
            training_tools=os.environ.get("TRAINING_TOOLS", "off") == "on",
            garmin_tokens=os.environ.get("GARMIN_TOKENS_PATH") or None,
            watch_words=_words(os.environ.get("WATCH_WORDS", "left,right,segment")),
        )
