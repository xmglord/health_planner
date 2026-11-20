"""Sign-in with Google for one account (ADR 0005, item 4; R5.7).

Authorization code flow with PKCE, `state` and `nonce`, scopes `openid email`. The ID token is
read from Google's token endpoint over TLS, server to server, so its signature is not checked:
OpenID Connect Core 1.0, section 3.1.3.7, item 6, lets TLS server validation stand in for it in
that case. Its claims are checked: issuer, audience, expiry, nonce, the configured email and
`email_verified`.
"""

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx2

ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
TIMEOUT_S = 10.0


class SignInError(Exception):
    pass


@dataclass(frozen=True)
class GoogleConfig:
    client_id: str
    client_secret: str
    authorization_endpoint: str
    token_endpoint: str
    redirect_uri: str
    owner_email: str


@dataclass(frozen=True)
class Attempt:
    """What the callback needs to finish one sign-in, kept server side and keyed by `state`."""

    request_id: str
    nonce: str
    code_verifier: str
    started_at: float


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def start(config: GoogleConfig, request_id: str) -> tuple[str, str, Attempt]:
    """The URL to send the browser to, the `state` that will come back, and what to keep."""
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    query = urlencode(
        {
            "client_id": config.client_id,
            "redirect_uri": config.redirect_uri,
            "response_type": "code",
            "scope": "openid email",
            "state": state,
            "nonce": nonce,
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    return (
        f"{config.authorization_endpoint}?{query}",
        state,
        Attempt(request_id, nonce, verifier, time.time()),
    )


def _claims(id_token: str) -> dict[str, Any]:
    try:
        payload = id_token.split(".")[1]
        claims: dict[str, Any] = json.loads(
            base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        )
    except (IndexError, ValueError) as exc:
        raise SignInError("malformed ID token") from exc
    return claims


async def finish(
    config: GoogleConfig, http: httpx2.AsyncClient, attempt: Attempt, code: str
) -> str:
    """Exchange the code and return the verified email, or raise SignInError."""
    response = await http.post(
        config.token_endpoint,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.redirect_uri,
            "client_id": config.client_id,
            "client_secret": config.client_secret,
            "code_verifier": attempt.code_verifier,
        },
        timeout=TIMEOUT_S,
    )
    if response.status_code != 200:
        raise SignInError(f"token endpoint returned HTTP {response.status_code}")
    id_token = response.json().get("id_token")
    if not isinstance(id_token, str):
        raise SignInError("no ID token in the response")
    claims = _claims(id_token)
    if claims.get("iss") not in ISSUERS:
        raise SignInError("unexpected issuer")
    audience = claims.get("aud")
    if audience != config.client_id and not (
        isinstance(audience, list) and config.client_id in audience
    ):
        raise SignInError("ID token issued to another client")
    if not isinstance(claims.get("exp"), int | float) or claims["exp"] < time.time():
        raise SignInError("ID token expired")
    if not secrets.compare_digest(str(claims.get("nonce", "")), attempt.nonce):
        raise SignInError("nonce mismatch")
    email = str(claims.get("email", "")).strip().lower()
    if claims.get("email_verified") is not True or email != config.owner_email:
        raise SignInError("not the owner's account")
    return email
