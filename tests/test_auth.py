"""The authorization server end to end (ADR 0005; R5.1-R5.9), with Google served by a fake, so
no request leaves the test. Client documents are pinned, never fetched.

Grows out of the scripted client of spikes/mcp_cimd/test_flow.py.
"""

import base64
import hashlib
import json
import secrets
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import time as clock
from typing import Any
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import httpx2
import pytest
import sqlalchemy as sa
from starlette.testclient import TestClient

from health_planner.app import build_app
from health_planner.auth.cimd import CimdError, CimdRegistry, load_pinned_documents
from health_planner.auth.provider import revoke_all
from health_planner.config import AuthSettings, Settings
from health_planner.db import schema as t

PUBLIC_URL = "https://health.example.test"
RESOURCE = f"{PUBLIC_URL}/mcp"
OWNER = "owner@example.test"
WEB = "https://claude.ai/oauth/mcp-oauth-client-metadata"
CODE = "https://claude.ai/oauth/claude-code-client-metadata"
WEB_REDIRECT = "https://claude.ai/api/mcp/auth_callback"
UNLISTED = "https://unlisted.example.test/client.json"
GOOGLE_AUTHORIZE = "https://google.example.test/auth"
GOOGLE_TOKEN = "https://google.example.test/token"  # noqa: S105 - a URL

DOCUMENTS = {
    WEB: {
        "client_id": WEB,
        "client_name": "Claude",
        "redirect_uris": [WEB_REDIRECT],
        "token_endpoint_auth_method": "none",
    },
    CODE: {
        "client_id": CODE,
        "client_name": "Claude Code",
        "redirect_uris": ["http://localhost/callback", "http://127.0.0.1/callback"],
        "token_endpoint_auth_method": "none",
    },
}


@dataclass
class FakeWorld:
    """Google's token endpoint."""

    email: str = OWNER
    email_verified: bool = True
    nonces: dict[str, str] = field(default_factory=dict)  # Google code -> nonce

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url == GOOGLE_TOKEN:
            form = parse_qs(request.content.decode())
            nonce = self.nonces[form["code"][0]]
            claims = {
                "iss": "https://accounts.google.com",
                "aud": "google-client",
                "exp": time.time() + 300,
                "nonce": nonce,
                "email": self.email,
                "email_verified": self.email_verified,
            }
            payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
            return httpx2.Response(
                200, json={"id_token": f"e30.{payload}.sig", "access_token": "unused"}
            )
        return httpx2.Response(404)


@pytest.fixture
def world() -> FakeWorld:
    return FakeWorld()


@pytest.fixture
def client(engine: sa.Engine, world: FakeWorld) -> Iterator[TestClient]:
    auth = AuthSettings(
        public_url=PUBLIC_URL,
        owner_email=OWNER,
        google_client_id="google-client",
        google_client_secret="google-secret",  # noqa: S106 - a test value
        google_authorization_endpoint=GOOGLE_AUTHORIZE,
        google_token_endpoint=GOOGLE_TOKEN,
        cimd_documents=DOCUMENTS,
    )
    settings = Settings("unused", ZoneInfo("America/Mexico_City"), clock(4), auth)
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(world.handle))
    with TestClient(build_app(settings, engine, http), base_url=PUBLIC_URL) as c:
        yield c


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    return verifier, challenge


def authorize(
    c: TestClient, client_id: str = WEB, redirect: str = WEB_REDIRECT, **extra: str
) -> httpx2.Response:
    _, challenge = pkce()
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "s1",
        "scope": "health",
        "resource": RESOURCE,
    } | extra
    return c.get("/authorize", params=params, follow_redirects=False)


def sign_in(
    c: TestClient,
    world: FakeWorld,
    client_id: str = WEB,
    redirect: str = WEB_REDIRECT,
    verifier_challenge: tuple[str, str] | None = None,
) -> tuple[httpx2.Response, str]:
    """Authorize, consent, go to Google and back. Returns the final redirect and the verifier."""
    verifier, challenge = verifier_challenge or pkce()
    r = c.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "s1",
            "scope": "health",
            "resource": RESOURCE,
        },
        follow_redirects=False,
    )
    assert r.status_code == 302, r.text
    consent = urlsplit(r.headers["location"])
    assert consent.path == "/auth/consent"
    page = c.get(f"{consent.path}?{consent.query}")
    assert page.status_code == 200
    request_id = parse_qs(consent.query)["request"][0]
    r = c.get("/auth/google/start", params={"request": request_id}, follow_redirects=False)
    google = parse_qs(urlsplit(r.headers["location"]).query)
    assert google["scope"] == ["openid email"]
    assert google["code_challenge_method"] == ["S256"]
    world.nonces["g-code"] = google["nonce"][0]
    r = c.get(
        "/auth/google/callback",
        params={"code": "g-code", "state": google["state"][0]},
        follow_redirects=False,
    )
    return r, verifier


def tokens(
    c: TestClient, world: FakeWorld, client_id: str = WEB, redirect: str = WEB_REDIRECT
) -> dict[str, Any]:
    r, verifier = sign_in(c, world, client_id, redirect)
    assert r.status_code == 302, r.text
    query = parse_qs(urlsplit(r.headers["location"]).query)
    response = c.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": query["code"][0],
            "redirect_uri": redirect,
            "client_id": client_id,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def refresh(c: TestClient, refresh_token: str, client_id: str = WEB) -> httpx2.Response:
    return c.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "resource": RESOURCE,
        },
    )


def call_mcp(c: TestClient, access_token: str | None) -> httpx2.Response:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": "server/discover",
    }
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    # Claude uses the stateless revision, which opens with server/discover (spike 4).
    meta = {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": meta}}
    return c.post("/mcp", headers=headers, json=body)


def test_discovery_metadata(client: TestClient) -> None:
    r = call_mcp(client, None)
    assert r.status_code == 401
    assert "resource_metadata=" in r.headers["www-authenticate"]
    resource = client.get("/.well-known/oauth-protected-resource/mcp").json()
    server = client.get("/.well-known/oauth-authorization-server").json()
    assert resource["resource"] == RESOURCE
    # R5.1: one issuer string everywhere, byte for byte.
    assert server["issuer"] == PUBLIC_URL == resource["authorization_servers"][0]
    assert server["client_id_metadata_document_supported"] is True
    assert server["token_endpoint_auth_methods_supported"] == ["none"]
    assert "registration_endpoint" not in server
    assert server["authorization_response_iss_parameter_supported"] is True


def test_full_flow_then_mcp(client: TestClient, world: FakeWorld) -> None:
    r, _ = sign_in(client, world)
    location = urlsplit(r.headers["location"])
    query = parse_qs(location.query)
    assert f"{location.scheme}://{location.netloc}{location.path}" == WEB_REDIRECT
    assert query["iss"] == [PUBLIC_URL]
    assert query["state"] == ["s1"]

    body = tokens(client, world)
    assert body["expires_in"] == 3600
    assert call_mcp(client, body["access_token"]).status_code == 200
    assert call_mcp(client, "not-a-token").status_code == 401


def test_tokens_are_stored_as_hashes(
    client: TestClient, world: FakeWorld, engine: sa.Engine
) -> None:
    body = tokens(client, world)
    with engine.connect() as conn:
        stored = {row.token_hash for row in conn.execute(sa.select(t.oauth_token))}
    assert len(stored) == 2
    assert body["access_token"] not in stored
    assert body["refresh_token"] not in stored


def test_refresh_rotates_and_reuse_revokes_the_login(client: TestClient, world: FakeWorld) -> None:
    first = tokens(client, world)
    second = refresh(client, first["refresh_token"])
    assert second.status_code == 200
    new = second.json()
    assert new["refresh_token"] != first["refresh_token"]
    assert call_mcp(client, first["access_token"]).status_code == 401  # replaced on refresh

    reused = refresh(client, first["refresh_token"])
    assert reused.status_code == 400
    assert reused.json()["error"] == "invalid_grant"
    # The reuse revoked the whole sign-in, including the tokens issued after it (R5.5).
    assert call_mcp(client, new["access_token"]).status_code == 401
    assert refresh(client, new["refresh_token"]).json()["error"] == "invalid_grant"


def test_unlisted_client_is_refused_and_logged(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    r = authorize(client, client_id=UNLISTED)
    assert r.status_code == 400
    assert any(
        '"client_rejected"' in rec.getMessage() and UNLISTED in rec.getMessage()
        for rec in caplog.records
    )


def test_foreign_resource_is_refused_at_authorize(client: TestClient) -> None:
    r = authorize(client, resource="https://elsewhere.example.test/mcp")
    assert r.status_code == 302
    assert parse_qs(urlsplit(r.headers["location"]).query)["error"] == ["invalid_target"]


def test_claude_code_loopback_on_any_port(client: TestClient, world: FakeWorld) -> None:
    body = tokens(client, world, client_id=CODE, redirect="http://localhost:53682/callback")
    assert call_mcp(client, body["access_token"]).status_code == 200


def test_unknown_redirect_is_refused(client: TestClient) -> None:
    r = authorize(client, redirect="https://attacker.example.test/cb")
    assert r.status_code == 400


@pytest.mark.parametrize(("email", "verified"), [("someone@example.test", True), (OWNER, False)])
def test_only_the_owner_signs_in(
    client: TestClient, world: FakeWorld, email: str, verified: bool
) -> None:
    world.email, world.email_verified = email, verified
    r, _ = sign_in(client, world)
    assert r.status_code == 403
    assert OWNER not in r.text  # the refusal does not reveal the allowed account


def test_revoke_all(client: TestClient, world: FakeWorld, engine: sa.Engine) -> None:
    body = tokens(client, world)
    assert revoke_all(engine) == 2
    assert call_mcp(client, body["access_token"]).status_code == 401


def test_pinned_documents_are_claudes_and_valid() -> None:
    """The shipped file holds exactly the two Claude clients, and each passes validation."""
    documents = load_pinned_documents()
    assert set(documents) == {WEB, CODE}
    registry = CimdRegistry(documents)
    web = registry.get(WEB)
    assert web is not None
    assert [str(u) for u in web.redirect_uris or []] == [WEB_REDIRECT]
    assert web.scope == "health"  # the document cannot widen the scope


@pytest.mark.parametrize(
    ("client_id", "document", "message"),
    [
        ("http://claude.example.test/c", {}, "https"),
        (WEB, {"client_id": CODE, "redirect_uris": [WEB_REDIRECT]}, "does not match"),
        (WEB, {"client_id": WEB, "redirect_uris": [WEB_REDIRECT], "client_secret": "x"}, "secret"),
        (
            WEB,
            {
                "client_id": WEB,
                "redirect_uris": [WEB_REDIRECT],
                "token_endpoint_auth_method": "client_secret_post",
            },
            "'none'",
        ),
        (WEB, {"client_id": WEB}, "redirect_uris"),
        (WEB, ["not", "an", "object"], "JSON object"),
    ],
)
def test_an_invalid_pinned_document_stops_startup(
    client_id: str, document: Any, message: str
) -> None:
    with pytest.raises(CimdError, match=message):
        CimdRegistry({client_id: document})


def test_logs_carry_no_data(
    client: TestClient, world: FakeWorld, caplog: pytest.LogCaptureFixture
) -> None:
    """R5.19: run the flow and a tool call; no log line may carry a token, a code or the email."""
    caplog.set_level("INFO")
    body = tokens(client, world)
    refresh(client, body["refresh_token"])
    call_mcp(client, body["access_token"])
    # The test client's own httpx2 log lines are the test navigating, not the server logging.
    lines = [r.getMessage() for r in caplog.records if not r.name.startswith("httpx")]
    assert any('"event": "request"' in line for line in lines)
    secrets_seen = [body["access_token"], body["refresh_token"], OWNER, "g-code", "google-secret"]
    for line in lines:
        for value in secrets_seen:
            assert value not in line, line
