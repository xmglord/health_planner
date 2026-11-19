"""Phase 2, task 4a spike: CIMD client registration on the SDK's authorization server.

Disposable. It answers one question: can the in-process authorization server of the official
Python SDK (``mcp`` 2.3.0) accept clients only through OAuth Client ID Metadata Documents
(CIMD), restricted to an allowlist, with Dynamic Client Registration switched off? See ADR 0005.

Differences from ``spikes/mcp_oauth`` (task 4):

- No client store. ``get_client`` treats the client ID as a CIMD URL. It fetches the document
  only when the URL is on ``CIMD_ALLOWLIST``; any other client ID is logged and refused without
  a fetch, so the real client IDs of the Claude surfaces show up in the event log.
- DCR is off, and the authorization server metadata is replaced: the SDK builds it with fixed
  values and advertises neither CIMD nor the ``none`` auth method.
- Loopback redirects match the document's loopback URIs on any port (RFC 8252 §7.3).
- Successful authorization responses carry ``iss`` (RFC 9207); tokens are bound to the
  connector URL (RFC 8707, ``validate_token_resource=True``).

The login stays a single password: Google sign-in is out of the spike's scope.

Evidence is written to ``$STATE_DIR/events.jsonl``. Token values are never logged; a short
hash identifies each token instead.
"""

import hashlib
import hmac
import html
import ipaddress
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx2
import uvicorn
from mcp.server.auth.handlers.metadata import MetadataHandler
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.server.auth.routes import build_metadata, cors_middleware
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull, OAuthMetadata, OAuthToken
from mcp_types import ToolAnnotations
from pydantic import AnyHttpUrl, AnyUrl, ValidationError
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

PUBLIC_URL = os.environ["PUBLIC_URL"].rstrip("/")
SPIKE_PASSWORD = os.environ["SPIKE_PASSWORD"]
STATE_DIR = Path(os.environ.get("STATE_DIR", "/data"))
# Comma-separated client metadata URLs. Empty means "observe": every client is refused and
# logged, which is how the Claude surfaces' client IDs are discovered.
CIMD_ALLOWLIST = {u.strip() for u in os.environ.get("CIMD_ALLOWLIST", "").split(",") if u.strip()}
# Only for the local scripted test, which serves its documents over plain HTTP on loopback.
CIMD_ALLOW_HTTP_LOOPBACK = os.environ.get("CIMD_ALLOW_HTTP_LOOPBACK") == "1"
ACCESS_TOKEN_TTL = int(os.environ.get("ACCESS_TOKEN_TTL", "3600"))
REFRESH_TOKEN_TTL = int(os.environ.get("REFRESH_TOKEN_TTL", str(30 * 24 * 3600)))
AUTH_CODE_TTL = 300
PENDING_LOGIN_TTL = 600
SCOPE = "health"

# CIMD fetch limits. The fetch runs inside the authorize and token requests, which Claude
# abandons after 10 s, so the timeout stays well under that.
CIMD_TIMEOUT_S = 3.0
CIMD_MAX_BYTES = 5 * 1024
CIMD_CACHE_S = 3600

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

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


def is_loopback(host: str | None) -> bool:
    if host is None:
        return False
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class CimdError(Exception):
    pass


def check_client_id_url(client_id: str) -> None:
    """Shape rules for a client ID that is a metadata URL (draft-ietf-oauth-client-id-metadata-document §3)."""
    parts = urlsplit(client_id)
    http_ok = CIMD_ALLOW_HTTP_LOOPBACK and parts.scheme == "http" and is_loopback(parts.hostname)
    if parts.scheme != "https" and not http_ok:
        raise CimdError("client_id must be an https URL")
    if not parts.path or parts.path == "/":
        raise CimdError("client_id must have a path")
    if parts.fragment or parts.username or parts.password:
        raise CimdError("client_id must not have a fragment or credentials")
    if any(seg in (".", "..") for seg in parts.path.split("/")):
        raise CimdError("client_id must not have dot segments")


class CimdClient(OAuthClientInformationFull):
    """A client built from a fetched metadata document.

    Redirect matching is exact, except that a loopback URI in the document matches the same
    scheme, host and path on any port, because Claude Code listens on an arbitrary port.
    """

    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        if redirect_uri is None:
            return super().validate_redirect_uri(redirect_uri)
        if self.redirect_uris and redirect_uri in self.redirect_uris:
            return redirect_uri
        req = urlsplit(str(redirect_uri))
        if req.scheme == "http" and is_loopback(req.hostname):
            for allowed in self.redirect_uris or []:
                reg = urlsplit(str(allowed))
                if (reg.scheme, reg.hostname, reg.path or "/") == (req.scheme, req.hostname, req.path or "/"):
                    return redirect_uri
        record("redirect_rejected", client_id=self.client_id, redirect_uri=str(redirect_uri))
        raise InvalidRedirectUriError(f"Redirect URI '{redirect_uri}' not in the client's metadata document")


class CimdProvider:
    """OAuth authorization server for one resource owner, with CIMD-only client registration.

    Access and refresh tokens persist to a JSON file; client documents are cached in memory and
    re-fetched after a restart. Authorization codes and pending logins stay in memory.
    """

    def __init__(self) -> None:
        self.client_cache: dict[str, tuple[float, CimdClient]] = {}
        self.access_tokens: dict[str, AccessToken] = {}
        self.refresh_tokens: dict[str, RefreshToken] = {}
        self.refresh_counts: dict[str, int] = {}
        self.auth_codes: dict[str, AuthorizationCode] = {}
        self.pending: dict[str, tuple[float, str, AuthorizationParams]] = {}
        self.failed_logins: list[float] = []
        self.http = httpx2.AsyncClient(
            timeout=CIMD_TIMEOUT_S,
            follow_redirects=False,
            headers={"Accept": "application/json"},
        )
        self._load()

    # Persistence ---------------------------------------------------------------

    def _load(self) -> None:
        if not STATE_FILE.exists():
            return
        raw = json.loads(STATE_FILE.read_text())
        self.access_tokens = {k: AccessToken.model_validate(v) for k, v in raw["access_tokens"].items()}
        self.refresh_tokens = {k: RefreshToken.model_validate(v) for k, v in raw["refresh_tokens"].items()}
        self.refresh_counts = raw.get("refresh_counts", {})

    def _save(self) -> None:
        now = time.time()
        self.access_tokens = {k: v for k, v in self.access_tokens.items() if (v.expires_at or now + 1) > now}
        self.refresh_tokens = {k: v for k, v in self.refresh_tokens.items() if (v.expires_at or now + 1) > now}
        data = {
            "access_tokens": {k: v.model_dump(mode="json") for k, v in self.access_tokens.items()},
            "refresh_tokens": {k: v.model_dump(mode="json") for k, v in self.refresh_tokens.items()},
            "refresh_counts": self.refresh_counts,
        }
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(STATE_FILE)

    # Client lookup through CIMD -------------------------------------------------

    async def _fetch_document(self, client_id: str) -> CimdClient:
        async with self.http.stream("GET", client_id) as resp:
            if resp.status_code != 200:
                raise CimdError(f"metadata document returned HTTP {resp.status_code}")
            body = b""
            async for chunk in resp.aiter_bytes():
                body += chunk
                if len(body) > CIMD_MAX_BYTES:
                    raise CimdError("metadata document too large")
        try:
            doc = json.loads(body)
        except ValueError as exc:
            raise CimdError("metadata document is not JSON") from exc
        if not isinstance(doc, dict):
            raise CimdError("metadata document is not a JSON object")
        if doc.get("client_id") != client_id:
            raise CimdError("document client_id does not match the URL it was fetched from")
        if "client_secret" in doc or "client_secret_expires_at" in doc:
            raise CimdError("document must not carry a client secret")
        method = doc.get("token_endpoint_auth_method", "none")
        if method != "none":
            # private_key_jwt is allowed by the draft but not supported here.
            raise CimdError(f"unsupported token_endpoint_auth_method {method!r}")
        if not doc.get("redirect_uris"):
            raise CimdError("document has no redirect_uris")
        record(
            "cimd_fetched",
            client_id=client_id,
            client_name=doc.get("client_name"),
            redirect_uris=doc.get("redirect_uris"),
            grant_types=doc.get("grant_types"),
            scope=doc.get("scope"),
            keys=sorted(doc),
        )
        try:
            return CimdClient(
                client_id=client_id,
                client_name=doc.get("client_name"),
                redirect_uris=doc["redirect_uris"],
                token_endpoint_auth_method="none",
                grant_types=["authorization_code", "refresh_token"],
                response_types=["code"],
                # The server decides the scope; the document cannot widen it.
                scope=SCOPE,
            )
        except ValidationError as exc:
            raise CimdError(f"document fields invalid: {exc.errors()[0]['msg']}") from exc

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        cached = self.client_cache.get(client_id)
        if cached and cached[0] > time.time():
            return cached[1]
        if client_id not in CIMD_ALLOWLIST:
            record("client_rejected", client_id=client_id, reason="not on allowlist")
            return None
        try:
            check_client_id_url(client_id)
            client = await self._fetch_document(client_id)
        except (CimdError, httpx2.HTTPError) as exc:
            record("client_rejected", client_id=client_id, reason=f"{type(exc).__name__}: {exc}")
            return None
        self.client_cache[client_id] = (time.time() + CIMD_CACHE_S, client)
        return client

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        # Unreachable: the registration route is not mounted.
        raise NotImplementedError("dynamic client registration is disabled")

    def cached_client(self, client_id: str) -> CimdClient | None:
        cached = self.client_cache.get(client_id)
        return cached[1] if cached else None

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
        entry = self.pending.pop(request_id, None)
        if entry is None or entry[0] + PENDING_LOGIN_TTL < time.time():
            return None
        _, client_id, params = entry
        code = secrets.token_urlsafe(32)
        self.auth_codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [SCOPE],
            expires_at=time.time() + AUTH_CODE_TTL,
            client_id=client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject="owner",
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state, iss=PUBLIC_URL)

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
provider = CimdProvider()

registration = ClientRegistrationOptions(enabled=False, valid_scopes=[SCOPE], default_scopes=[SCOPE])
revocation = RevocationOptions(enabled=True)

server = MCPServer(
    name="health-planner-cimd-spike",
    instructions="Spike server. One read-only tool to verify the OAuth connection.",
    auth_server_provider=provider,
    auth=AuthSettings(
        issuer_url=PUBLIC_URL,
        resource_server_url=f"{PUBLIC_URL}/mcp",
        validate_token_resource=True,
        required_scopes=[SCOPE],
        client_registration_options=registration,
        revocation_options=revocation,
    ),
)


def cimd_metadata_route() -> Route:
    """Authorization server metadata with the two values Claude checks before using CIMD."""
    metadata = build_metadata(AnyHttpUrl(PUBLIC_URL), None, registration, revocation)
    metadata.token_endpoint_auth_methods_supported = ["none"]
    metadata.revocation_endpoint_auth_methods_supported = ["none"]
    metadata.client_id_metadata_document_supported = True
    metadata.authorization_response_iss_parameter_supported = True
    # AnyHttpUrl(PUBLIC_URL) serializes with a trailing slash, but RFC 9207 compares `iss` with
    # the metadata issuer as exact strings, and the protected resource metadata lists the
    # issuer without it. Claude web and Claude Code both abort the flow on the mismatch.
    # OAuthMetadata preserves an empty path, so re-validating from the string keeps it bare.
    metadata = OAuthMetadata.model_validate({**metadata.model_dump(mode="json", exclude_none=True), "issuer": PUBLIC_URL})
    return Route(
        "/.well-known/oauth-authorization-server",
        endpoint=cors_middleware(MetadataHandler(metadata).handle, ["GET", "OPTIONS"]),
        methods=["GET", "OPTIONS"],
    )


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def whoami() -> dict[str, Any]:
    """Report which OAuth client is calling and the state of its current token."""
    token = get_access_token()
    if token is None:
        return {"authenticated": False}
    client = provider.cached_client(token.client_id)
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
.err{{color:#b00}}.warn{{background:#fff3cd;padding:.5rem}}code{{word-break:break-all}}</style></head>
<body><h1>Authorize connector</h1>
<p><b>{client}</b> wants access.</p>
<p>After you sign in, you go to <b>{host}</b>.<br><code>{redirect}</code></p>
{warning}
<p class="err">{error}</p>
<form method="post" action="/login">
<input type="hidden" name="request" value="{request}">
<input type="password" name="password" placeholder="Password" autofocus required>
<button type="submit">Authorize</button></form></body></html>"""

LOOPBACK_WARNING = (
    '<p class="warn">This redirect goes to a program on this computer. '
    "Continue only if you started the connection from Claude Code yourself.</p>"
)


def render_login(request_id: str, error: str = "") -> Response:
    entry = provider.pending.get(request_id)
    if entry is None:
        return HTMLResponse("<p>Unknown or expired authorization request.</p>", status_code=400)
    client = provider.cached_client(entry[1])
    redirect = str(entry[2].redirect_uri)
    host = urlsplit(redirect).hostname or ""
    return HTMLResponse(
        LOGIN_PAGE.format(
            client=html.escape((client.client_name if client else None) or entry[1]),
            host=html.escape(host),
            redirect=html.escape(redirect),
            warning=LOOPBACK_WARNING if is_loopback(host) else "",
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
    return JSONResponse({"status": "ok", "allowlist": sorted(CIMD_ALLOWLIST)})


def build_app():
    public_host = PUBLIC_URL.split("://", 1)[1]
    app = server.streamable_http_app(
        host="0.0.0.0",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[public_host, "127.0.0.1:8000", "localhost:8000"],
            allowed_origins=["https://claude.ai", "https://claude.com"],
        ),
    )
    # Swap the SDK's fixed metadata route for one that advertises CIMD.
    paths = [getattr(r, "path", None) for r in app.router.routes]
    index = paths.index("/.well-known/oauth-authorization-server")
    app.router.routes[index] = cimd_metadata_route()
    assert "/register" not in paths, "DCR route must not be mounted"
    return app


if __name__ == "__main__":
    record("startup", allowlist=sorted(CIMD_ALLOWLIST), http_loopback=CIMD_ALLOW_HTTP_LOOPBACK)
    uvicorn.run(build_app(), host="0.0.0.0", port=8000, proxy_headers=True, forwarded_allow_ips="*")
