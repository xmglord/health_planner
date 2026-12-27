"""The HTTP application: the MCP server behind its authorization server (ADR 0005)."""

import asyncio
import html
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx2
import sqlalchemy as sa
from mcp.server.auth.handlers.metadata import (
    MetadataHandler,
    ProtectedResourceMetadataHandler,
)
from mcp.server.auth.routes import build_metadata, cors_middleware
from mcp.server.auth.settings import AuthSettings as McpAuthSettings
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthMetadata, ProtectedResourceMetadata
from pydantic import AnyHttpUrl
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from health_planner.api.phone import phone_routes, public_routes
from health_planner.auth import android, google
from health_planner.auth.cimd import SCOPE, CimdRegistry, is_loopback
from health_planner.auth.provider import OwnerAuthProvider
from health_planner.config import AuthSettings, Settings
from health_planner.ops import OpsSettings, run_forever
from health_planner.request_log import RequestLog
from health_planner.server import build_server, watch_of
from health_planner.service import adapt, eating_out, labels, week_ideas
from health_planner.service.garmin import Watch

log = logging.getLogger("health_planner.auth")

REGISTRATION = ClientRegistrationOptions(
    enabled=False, valid_scopes=[SCOPE], default_scopes=[SCOPE]
)
REVOCATION = RevocationOptions(enabled=True)
SIGN_IN_TTL_S = 600


def metadata_route(auth: AuthSettings) -> Route:
    """Authorization server metadata advertising CIMD and the `none` auth method (R5.1, R5.2)."""
    metadata = build_metadata(AnyHttpUrl(auth.public_url), None, REGISTRATION, REVOCATION)
    metadata.token_endpoint_auth_methods_supported = ["none"]
    metadata.revocation_endpoint_auth_methods_supported = ["none"]
    metadata.client_id_metadata_document_supported = True
    metadata.authorization_response_iss_parameter_supported = True
    # AnyHttpUrl adds a trailing slash, but `iss` is compared byte for byte with the issuer and
    # the resource metadata lists it without one; spike 4a failed on exactly this.
    fields = metadata.model_dump(mode="json", exclude_none=True) | {"issuer": auth.public_url}
    metadata = OAuthMetadata.model_validate(fields)
    return Route(
        "/.well-known/oauth-authorization-server",
        endpoint=cors_middleware(MetadataHandler(metadata).handle, ["GET", "OPTIONS"]),
        methods=["GET", "OPTIONS"],
    )


def resource_metadata_route(auth: AuthSettings) -> Route:
    """Protected resource metadata whose authorization server is the bare issuer string (R5.1).

    The SDK's model turns it into a URL with a trailing slash, which no longer equals the
    issuer and the `iss` of every authorization response; Claude aborts on the mismatch.
    """
    metadata = ProtectedResourceMetadata.model_validate(
        {
            "resource": auth.resource,
            "authorization_servers": [auth.public_url],
            "scopes_supported": [SCOPE],
        }
    )
    return Route(
        "/.well-known/oauth-protected-resource/mcp",
        endpoint=cors_middleware(
            ProtectedResourceMetadataHandler(metadata).handle, ["GET", "OPTIONS"]
        ),
        methods=["GET", "OPTIONS"],
    )


PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>health_planner</title>
<style>body{{font-family:system-ui;max-width:30rem;margin:3rem auto;padding:0 1rem}}
.warn{{background:#fff3cd;padding:.5rem}}code{{word-break:break-all}}a.button{{display:block;
text-align:center;padding:.75rem;background:#1a73e8;color:#fff;text-decoration:none;
border-radius:.25rem}}</style></head><body>{body}</body></html>"""

LOOPBACK_WARNING = (
    '<p class="warn">This goes to a program on this computer. Continue only if you started '
    "the connection from Claude Code yourself.</p>"
)


def page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(body=body), status_code=status)


def build_app(
    settings: Settings,
    engine: sa.Engine,
    http: httpx2.AsyncClient | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ops: OpsSettings | None = None,
    label_reader: labels.Reader | None = None,
    week_helper: week_ideas.Helper | None = None,
    dish_reader: eating_out.DishReader | None = None,
    trainer: adapt.Trainer | None = None,
    watch: Watch | None = None,
) -> Starlette:
    auth = settings.auth
    if auth is None:
        raise ValueError("the HTTP application needs its authorization settings")
    http = http or httpx2.AsyncClient(headers={"Accept": "application/json"})
    documents = dict(auth.cimd_documents)
    if auth.android_cert_sha256:
        documents[android.client_id(auth)] = android.client_document(auth)
    clients = CimdRegistry(documents)
    provider = OwnerAuthProvider(auth, engine, clients)
    google_config = google.GoogleConfig(
        client_id=auth.google_client_id,
        client_secret=auth.google_client_secret,
        authorization_endpoint=auth.google_authorization_endpoint,
        token_endpoint=auth.google_token_endpoint,
        redirect_uri=f"{auth.public_url}/auth/google/callback",
        owner_email=auth.owner_email,
    )
    attempts: dict[str, google.Attempt] = {}
    watch = watch or watch_of(settings)

    server = build_server(
        settings,
        engine,
        now=now,
        watch=watch,
        auth_server_provider=provider,
        auth=McpAuthSettings(
            issuer_url=AnyHttpUrl(auth.public_url),
            resource_server_url=AnyHttpUrl(auth.resource),
            validate_token_resource=True,
            required_scopes=[SCOPE],
            client_registration_options=REGISTRATION,
            revocation_options=REVOCATION,
        ),
    )

    async def consent(request: Request) -> Response:
        request_id = request.query_params.get("request", "")
        pending = provider.pending_request(request_id)
        if pending is None:
            return page("<p>Unknown or expired authorization request.</p>", 400)
        client = clients.clients.get(pending.client_id)
        redirect = str(pending.params.redirect_uri)
        host = urlsplit(redirect).hostname or ""
        name = (client.client_name if client else None) or pending.client_id
        warning = LOOPBACK_WARNING if is_loopback(host) else ""
        return page(
            f"<h1>Connect to health_planner</h1><p><b>{html.escape(name)}</b> asks for access.</p>"
            f"<p>After you sign in, you return to <b>{html.escape(host)}</b>.<br>"
            f"<code>{html.escape(redirect)}</code></p>{warning}"
            f'<a class="button" href="/auth/google/start?request={html.escape(request_id)}">'
            "Sign in with Google</a>"
        )

    async def google_start(request: Request) -> Response:
        request_id = request.query_params.get("request", "")
        if provider.pending_request(request_id) is None:
            return page("<p>Unknown or expired authorization request.</p>", 400)
        cutoff = time.time() - SIGN_IN_TTL_S
        for state in [s for s, a in attempts.items() if a.started_at < cutoff]:
            del attempts[state]
        url, state, attempt = google.start(google_config, request_id)
        attempts[state] = attempt
        return RedirectResponse(url, status_code=302)

    async def google_callback(request: Request) -> Response:
        attempt = attempts.pop(request.query_params.get("state", ""), None)
        code = request.query_params.get("code")
        if attempt is None or code is None or attempt.started_at + SIGN_IN_TTL_S < time.time():
            return page(
                "<p>Sign-in expired or was cancelled. Start again from the app you came from.</p>",
                400,
            )
        try:
            await google.finish(google_config, http, attempt, code)
        except (google.SignInError, httpx2.HTTPError) as exc:
            log.info(json.dumps({"event": "sign_in_refused", "reason": str(exc)}))
            # Says nothing about which account is allowed (R5.7).
            return page("<p>This account cannot use this server.</p>", 403)
        target = provider.complete(attempt.request_id)
        if target is None:
            return page(
                "<p>Authorization request expired. Start again from the app you came from.</p>", 400
            )
        return RedirectResponse(target, status_code=302)

    async def health(request: Request) -> Response:
        return JSONResponse({"status": "ok"})

    public_host = urlsplit(auth.public_url).netloc
    app = server.streamable_http_app(
        host="0.0.0.0",  # noqa: S104 - inside the container
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[public_host, "127.0.0.1:8000", "localhost:8000"],
            allowed_origins=["https://claude.ai", "https://claude.com"],
        ),
    )
    paths = [getattr(r, "path", None) for r in app.router.routes]
    if "/register" in paths:
        raise RuntimeError("dynamic client registration must not be mounted (ADR 0005)")
    routes = app.router.routes
    routes[paths.index("/.well-known/oauth-authorization-server")] = metadata_route(auth)
    routes[paths.index("/.well-known/oauth-protected-resource/mcp")] = resource_metadata_route(auth)
    routes.extend(
        [
            Route("/auth/consent", consent, methods=["GET"]),
            Route("/auth/google/start", google_start, methods=["GET"]),
            Route("/auth/google/callback", google_callback, methods=["GET"]),
            Route("/health", health, methods=["GET"]),
        ]
    )
    if auth.android_cert_sha256:
        routes.extend(
            phone_routes(
                settings,
                auth,
                engine,
                provider,
                now,
                label_reader,
                watch,
                week_helper,
                dish_reader,
                trainer,
            )
        )
        routes.extend(public_routes(auth, page))
    app.add_middleware(RequestLog)
    if ops is not None:
        app.router.lifespan_context = with_ops(app.router.lifespan_context, ops, http)
    return app


def with_ops(inner: Callable, ops: OpsSettings, http: httpx2.AsyncClient) -> Callable:  # type: ignore[type-arg]
    """Run the replication checks beside the server for as long as it lives (R5.15, R5.16)."""

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[object]:
        async with inner(app) as state:
            task = asyncio.create_task(run_forever(ops, http))
            try:
                yield state
            finally:
                task.cancel()

    return lifespan
