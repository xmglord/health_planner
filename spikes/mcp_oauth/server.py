"""Phase 1, task 4 spike: a remote MCP server with its own OAuth authorization server.

Disposable. It answers one question: can the official Python SDK serve a remote MCP
connector to the Claude apps, with OAuth handled in-process, for a single user? It is
not the backend; nothing here is assumed to survive Phase 2.

Evidence is written to ``$STATE_DIR/events.jsonl``, one JSON object per OAuth or tool
event. Token values are never logged; a short hash identifies each token instead.
"""

import hashlib
import hmac
import html
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    RegistrationError,
    construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from mcp_types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

PUBLIC_URL = os.environ["PUBLIC_URL"].rstrip("/")
SPIKE_PASSWORD = os.environ["SPIKE_PASSWORD"]
STATE_DIR = Path(os.environ.get("STATE_DIR", "/data"))
# Short on purpose, so a refresh happens within one sitting and can be observed.
ACCESS_TOKEN_TTL = int(os.environ.get("ACCESS_TOKEN_TTL", "300"))
REFRESH_TOKEN_TTL = int(os.environ.get("REFRESH_TOKEN_TTL", str(30 * 24 * 3600)))
AUTH_CODE_TTL = 300
PENDING_LOGIN_TTL = 600
SCOPE = "health"

# Claude registers its own redirect URIs through DCR. Anything else is refused, so a
# stranger who finds the URL cannot register a client that redirects codes to them.
CLAUDE_CALLBACKS = {"https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback"}
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]"}

# Five wrong passwords lock the login for fifteen minutes. The URL is public.
MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 900

STATE_FILE = STATE_DIR / "state.json"
EVENTS_FILE = STATE_DIR / "events.jsonl"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("spike")


def fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:10]


def record(event: str, **fields: Any) -> None:
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, **fields}
    with EVENTS_FILE.open("a") as fh:
        fh.write(json.dumps(entry) + "\n")
    log.info("%s %s", event, json.dumps(fields))


def redirect_allowed(uri: str) -> bool:
    if uri in CLAUDE_CALLBACKS:
        return True
    # Claude Code uses a loopback redirect on an arbitrary port (RFC 8252 section 7.3).
    scheme, _, rest = uri.partition("://")
    host = rest.split("/", 1)[0].rsplit(":", 1)[0] if not rest.startswith("[") else rest.split("]", 1)[0] + "]"
    return scheme == "http" and host in LOOPBACK_HOSTS


class SingleUserProvider:
    """OAuth authorization server for exactly one resource owner, behind one password.

    Clients, access tokens and refresh tokens persist to a JSON file so a container
    restart does not disconnect the connector. Authorization codes and pending logins
    are short-lived and stay in memory.
    """

    def __init__(self) -> None:
        self.clients: dict[str, OAuthClientInformationFull] = {}
        self.access_tokens: dict[str, AccessToken] = {}
        self.refresh_tokens: dict[str, RefreshToken] = {}
        self.refresh_counts: dict[str, int] = {}
        self.auth_codes: dict[str, AuthorizationCode] = {}
        self.pending: dict[str, tuple[float, str, AuthorizationParams]] = {}
        self.failed_logins: list[float] = []
        self._load()

    # Persistence ---------------------------------------------------------------

    def _load(self) -> None:
        if not STATE_FILE.exists():
            return
        raw = json.loads(STATE_FILE.read_text())
        self.clients = {k: OAuthClientInformationFull.model_validate(v) for k, v in raw["clients"].items()}
        self.access_tokens = {k: AccessToken.model_validate(v) for k, v in raw["access_tokens"].items()}
        self.refresh_tokens = {k: RefreshToken.model_validate(v) for k, v in raw["refresh_tokens"].items()}
        self.refresh_counts = raw.get("refresh_counts", {})

    def _save(self) -> None:
        now = time.time()
        self.access_tokens = {k: v for k, v in self.access_tokens.items() if (v.expires_at or now + 1) > now}
        self.refresh_tokens = {k: v for k, v in self.refresh_tokens.items() if (v.expires_at or now + 1) > now}
        data = {
            "clients": {k: v.model_dump(mode="json") for k, v in self.clients.items()},
            "access_tokens": {k: v.model_dump(mode="json") for k, v in self.access_tokens.items()},
            "refresh_tokens": {k: v.model_dump(mode="json") for k, v in self.refresh_tokens.items()},
            "refresh_counts": self.refresh_counts,
        }
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(STATE_FILE)

    # Client registration (RFC 7591) -------------------------------------------

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return self.clients.get(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(u) for u in client_info.redirect_uris or []]
        rejected = [u for u in uris if not redirect_allowed(u)]
        record(
            "register",
            client_id=client_info.client_id,
            client_name=client_info.client_name,
            redirect_uris=uris,
            auth_method=client_info.token_endpoint_auth_method,
            grant_types=client_info.grant_types,
            accepted=not rejected,
        )
        if rejected:
            raise RegistrationError("invalid_redirect_uri", f"redirect URI not allowed: {rejected[0]}")
        self.clients[client_info.client_id] = client_info
        self._save()

    # Authorization -------------------------------------------------------------

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        request_id = secrets.token_urlsafe(32)
        self.pending[request_id] = (time.time(), client.client_id, params)
        record(
            "authorize",
            client_id=client.client_id,
            redirect_uri=str(params.redirect_uri),
            scopes=params.scopes,
            resource=params.resource,
            has_state=params.state is not None,
        )
        return f"{PUBLIC_URL}/login?request={request_id}"

    def locked_out(self) -> bool:
        cutoff = time.time() - LOCKOUT_SECONDS
        self.failed_logins = [t for t in self.failed_logins if t > cutoff]
        return len(self.failed_logins) >= MAX_FAILED_LOGINS

    def complete_login(self, request_id: str) -> str | None:
        """Turn an approved pending request into an authorization code redirect."""
        entry = self.pending.pop(request_id, None)
        if entry is None or entry[0] + PENDING_LOGIN_TTL < time.time():
            return None
        _, client_id, params = entry
        client = self.clients[client_id]
        code = secrets.token_urlsafe(32)
        self.auth_codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or (client.scope or SCOPE).split(),
            expires_at=time.time() + AUTH_CODE_TTL,
            client_id=client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject="owner",
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        code = self.auth_codes.get(authorization_code)
        return code if code and code.client_id == client.client_id else None

    def _issue(self, client_id: str, scopes: list[str], resource: str | None) -> OAuthToken:
        now = int(time.time())
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.access_tokens[access] = AccessToken(
            token=access,
            client_id=client_id,
            scopes=scopes,
            expires_at=now + ACCESS_TOKEN_TTL,
            resource=resource,
            subject="owner",
        )
        self.refresh_tokens[refresh] = RefreshToken(
            token=refresh,
            client_id=client_id,
            scopes=scopes,
            expires_at=now + REFRESH_TOKEN_TTL,
            resource=resource,
            subject="owner",
        )
        self._save()
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=ACCESS_TOKEN_TTL,
            refresh_token=refresh,
            scope=" ".join(scopes),
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        self.auth_codes.pop(authorization_code.code, None)
        token = self._issue(client.client_id, authorization_code.scopes, authorization_code.resource)
        record(
            "code_exchange",
            client_id=client.client_id,
            access=fingerprint(token.access_token),
            refresh=fingerprint(token.refresh_token or ""),
            resource=authorization_code.resource,
        )
        return token

    # Refresh, with rotation ----------------------------------------------------

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        token = self.refresh_tokens.get(refresh_token)
        if token is None or token.client_id != client.client_id:
            # A rotated-out or unknown token. The SDK answers invalid_grant.
            record("refresh_rejected", client_id=client.client_id, refresh=fingerprint(refresh_token))
            return None
        return token

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        self.refresh_tokens.pop(refresh_token.token, None)
        for key in [k for k, v in self.access_tokens.items() if v.client_id == client.client_id]:
            del self.access_tokens[key]
        self.refresh_counts[client.client_id] = self.refresh_counts.get(client.client_id, 0) + 1
        token = self._issue(client.client_id, scopes or refresh_token.scopes, refresh_token.resource)
        record(
            "refresh",
            client_id=client.client_id,
            old_refresh=fingerprint(refresh_token.token),
            new_refresh=fingerprint(token.refresh_token or ""),
            new_access=fingerprint(token.access_token),
            count=self.refresh_counts[client.client_id],
        )
        return token

    # Verification and revocation ----------------------------------------------

    async def load_access_token(self, token: str) -> AccessToken | None:
        access = self.access_tokens.get(token)
        if access is None:
            return None
        if access.expires_at and access.expires_at < time.time():
            record("access_expired", client_id=access.client_id, access=fingerprint(token))
            return None
        return access

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        self.access_tokens = {k: v for k, v in self.access_tokens.items() if v.client_id != token.client_id}
        self.refresh_tokens = {k: v for k, v in self.refresh_tokens.items() if v.client_id != token.client_id}
        self._save()
        record("revoke", client_id=token.client_id)


STATE_DIR.mkdir(parents=True, exist_ok=True)
provider = SingleUserProvider()

server = MCPServer(
    name="health-planner-spike",
    instructions="Spike server. One read-only tool to verify the OAuth connection.",
    auth_server_provider=provider,
    auth=AuthSettings(
        issuer_url=PUBLIC_URL,
        resource_server_url=f"{PUBLIC_URL}/mcp",
        validate_token_resource=False,
        required_scopes=[SCOPE],
        client_registration_options=ClientRegistrationOptions(
            enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]
        ),
        revocation_options=RevocationOptions(enabled=True),
    ),
)


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def whoami() -> dict[str, Any]:
    """Report which OAuth client is calling and the state of its current token."""
    token = get_access_token()
    if token is None:
        return {"authenticated": False}
    client = provider.clients.get(token.client_id)
    remaining = (token.expires_at or 0) - int(time.time())
    record("tool_call", tool="whoami", client_id=token.client_id, access=fingerprint(token.token))
    return {
        "authenticated": True,
        "client_id": token.client_id,
        "client_name": client.client_name if client else None,
        "scopes": token.scopes,
        "resource": token.resource,
        "access_token_expires_in_s": remaining,
        "refreshes_observed": provider.refresh_counts.get(token.client_id, 0),
        "server_time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


LOGIN_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>health_planner spike</title>
<style>body{{font-family:system-ui;max-width:28rem;margin:3rem auto;padding:0 1rem}}
input,button{{font-size:1rem;padding:.5rem;width:100%;box-sizing:border-box;margin:.25rem 0}}
.err{{color:#b00}}code{{word-break:break-all}}</style></head>
<body><h1>Authorize connector</h1>
<p><b>{client}</b> wants access.<br>Redirects to <code>{redirect}</code></p>
<p class="err">{error}</p>
<form method="post" action="/login">
<input type="hidden" name="request" value="{request}">
<input type="password" name="password" placeholder="Password" autofocus required>
<button type="submit">Authorize</button></form></body></html>"""


def render_login(request_id: str, error: str = "") -> Response:
    entry = provider.pending.get(request_id)
    if entry is None:
        return HTMLResponse("<p>Unknown or expired authorization request.</p>", status_code=400)
    client = provider.clients[entry[1]]
    return HTMLResponse(
        LOGIN_PAGE.format(
            client=html.escape(client.client_name or client.client_id),
            redirect=html.escape(str(entry[2].redirect_uri)),
            error=html.escape(error),
            request=html.escape(request_id),
        )
    )


@server.custom_route("/login", methods=["GET", "POST"])
async def login(request: Request) -> Response:
    if request.method == "GET":
        return render_login(request.query_params.get("request", ""))
    form = await request.form()
    request_id = str(form.get("request", ""))
    if provider.locked_out():
        record("login_locked")
        return HTMLResponse("<p>Too many failed attempts. Try again later.</p>", status_code=429)
    if not hmac.compare_digest(str(form.get("password", "")).encode(), SPIKE_PASSWORD.encode()):
        provider.failed_logins.append(time.time())
        record("login_failed", attempts=len(provider.failed_logins))
        return render_login(request_id, "Wrong password.")
    target = provider.complete_login(request_id)
    if target is None:
        return HTMLResponse("<p>Unknown or expired authorization request.</p>", status_code=400)
    record("login_ok")
    return RedirectResponse(target, status_code=302)


@server.custom_route("/health", methods=["GET"])
async def health(request: Request) -> Response:
    return JSONResponse({"status": "ok"})


if __name__ == "__main__":
    public_host = PUBLIC_URL.split("://", 1)[1]
    server.run(
        "streamable-http",
        host="0.0.0.0",
        port=8000,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[public_host, "127.0.0.1:8000", "localhost:8000"],
            allowed_origins=["https://claude.ai", "https://claude.com"],
        ),
    )
