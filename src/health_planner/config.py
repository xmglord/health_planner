"""Configuration from environment variables only (rule 3)."""

import os
from dataclasses import dataclass, field
from datetime import time
from zoneinfo import ZoneInfo

# Claude's published client metadata documents, read from spike 4a (docs/01-research.md).
CLAUDE_CLIENT_IDS = (
    "https://claude.ai/oauth/mcp-oauth-client-metadata",
    "https://claude.ai/oauth/claude-code-client-metadata",
)


def _list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return tuple(v.strip() for v in raw.split(",") if v.strip())


@dataclass(frozen=True)
class AuthSettings:
    """ADR 0005 and requirements R5.1-R5.9."""

    public_url: str  # the issuer; the connector is public_url + "/mcp"
    owner_email: str
    google_client_id: str
    google_client_secret: str
    cimd_allowlist: tuple[str, ...] = CLAUDE_CLIENT_IDS
    google_authorization_endpoint: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_token_endpoint: str = "https://oauth2.googleapis.com/token"  # noqa: S105 - a URL
    access_token_ttl_s: int = 3600
    refresh_token_idle_s: int = 30 * 24 * 3600
    cimd_allow_http_loopback: bool = False  # local tests only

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
            cimd_allowlist=_list("CIMD_ALLOWLIST", CLAUDE_CLIENT_IDS),
        )


@dataclass(frozen=True)
class Settings:
    database_url: str
    time_zone: ZoneInfo
    day_cutoff: time  # a write before it belongs to the previous diet day (I11)
    auth: AuthSettings | None = field(default=None)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.environ.get("DATABASE_URL", "sqlite:////data/health_planner.db"),
            time_zone=ZoneInfo(os.environ.get("TIME_ZONE", "America/Mexico_City")),
            day_cutoff=time.fromisoformat(os.environ.get("DAY_CUTOFF", "04:00")),
            auth=AuthSettings.from_env(),
        )
