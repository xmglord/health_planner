"""The OAuth authorization server for one resource owner (ADR 0005; R5.1-R5.9).

Built on the SDK's authorization components. Clients come only from CIMD; the user signs in with
Google; tokens persist as hashes in the database, so they survive restarts (spike 4) and a copy
of the data grants nothing.
"""

import hashlib
import json
import logging
import secrets
import time
from dataclasses import dataclass

import sqlalchemy as sa
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from health_planner.auth.cimd import SCOPE, CimdRegistry
from health_planner.config import AuthSettings
from health_planner.db import schema as t

log = logging.getLogger("health_planner.auth")

AUTH_CODE_TTL_S = 300
PENDING_TTL_S = 600
SUBJECT = "owner"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _event(event: str, **fields: object) -> None:
    log.info(json.dumps({"event": event, **fields}))


@dataclass(frozen=True)
class Pending:
    created_at: float
    client_id: str
    params: AuthorizationParams


class OwnerAuthProvider:
    def __init__(self, settings: AuthSettings, engine: sa.Engine, clients: CimdRegistry) -> None:
        self.settings = settings
        self.engine = engine
        self.clients = clients
        self.pending: dict[str, Pending] = {}
        self.codes: dict[str, AuthorizationCode] = {}

    # Clients --------------------------------------------------------------------------------

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return await self.clients.get(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        raise NotImplementedError("dynamic client registration is disabled (ADR 0005)")

    # Authorization --------------------------------------------------------------------------

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        if params.resource is not None and params.resource != self.settings.resource:
            # The SDK only checks the audience at /mcp; refuse a foreign resource here (R5.4).
            raise AuthorizeError(
                "invalid_target", "this server issues tokens only for its own resource"
            )
        self._expire_pending()
        request_id = secrets.token_urlsafe(32)
        self.pending[request_id] = Pending(time.time(), client.client_id, params)
        _event("authorize", client_id=client.client_id)
        return f"{self.settings.public_url}/auth/consent?request={request_id}"

    def _expire_pending(self) -> None:
        cutoff = time.time() - PENDING_TTL_S
        self.pending = {k: v for k, v in self.pending.items() if v.created_at > cutoff}

    def pending_request(self, request_id: str) -> Pending | None:
        self._expire_pending()
        return self.pending.get(request_id)

    def complete(self, request_id: str) -> str | None:
        """After a verified sign-in: issue a code and return the client's redirect."""
        entry = self.pending.pop(request_id, None)
        if entry is None or entry.created_at + PENDING_TTL_S < time.time():
            return None
        code = secrets.token_urlsafe(32)
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=entry.params.scopes or [SCOPE],
            expires_at=time.time() + AUTH_CODE_TTL_S,
            client_id=entry.client_id,
            code_challenge=entry.params.code_challenge,
            redirect_uri=entry.params.redirect_uri,
            redirect_uri_provided_explicitly=entry.params.redirect_uri_provided_explicitly,
            resource=self.settings.resource,
            subject=SUBJECT,
        )
        _event("signed_in", client_id=entry.client_id)
        # `iss` must equal the metadata issuer byte for byte (RFC 9207; spike 4a).
        return construct_redirect_uri(
            str(entry.params.redirect_uri),
            code=code,
            state=entry.params.state,
            iss=self.settings.public_url,
        )

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        code = self.codes.get(authorization_code)
        if code is None or code.client_id != client.client_id or code.expires_at < time.time():
            return None
        return code

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        self.codes.pop(authorization_code.code, None)
        family = secrets.token_urlsafe(16)
        return self._issue(client.client_id, authorization_code.scopes, family)

    # Tokens ---------------------------------------------------------------------------------

    def _issue(self, client_id: str, scopes: list[str], family: str) -> OAuthToken:
        now = int(time.time())
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        common = {
            "client_id": client_id,
            "scopes": scopes,
            "resource": self.settings.resource,
            "family": family,
        }
        with self.engine.begin() as conn:
            conn.execute(
                sa.insert(t.oauth_token),
                [
                    {
                        "token_hash": token_hash(access),
                        "kind": "access",
                        **common,
                        "expires_at": now + self.settings.access_token_ttl_s,
                    },
                    {
                        "token_hash": token_hash(refresh),
                        "kind": "refresh",
                        **common,
                        "expires_at": now + self.settings.refresh_token_idle_s,
                    },
                ],
            )
        return OAuthToken(
            access_token=access,
            token_type="Bearer",  # noqa: S106 - the OAuth token type
            expires_in=self.settings.access_token_ttl_s,
            refresh_token=refresh,
            scope=" ".join(scopes),
        )

    def _row(self, token: str, kind: str) -> sa.Row[tuple[object, ...]] | None:
        with self.engine.connect() as conn:
            return conn.execute(
                sa.select(t.oauth_token).where(
                    t.oauth_token.c.token_hash == token_hash(token), t.oauth_token.c.kind == kind
                )
            ).one_or_none()

    def revoke_family(self, family: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(sa.delete(t.oauth_token).where(t.oauth_token.c.family == family))

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        row = self._row(refresh_token, "refresh")
        if row is None or row.client_id != client.client_id:
            _event("refresh_rejected", client_id=client.client_id)
            return None
        if row.used_at is not None:
            # A rotated token came back: a copy exists. Revoke the whole sign-in (R5.5).
            self.revoke_family(row.family)
            _event("refresh_reused", client_id=client.client_id)
            return None
        if row.expires_at < time.time():
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=row.client_id,
            scopes=row.scopes,
            expires_at=row.expires_at,
            resource=row.resource,
            subject=SUBJECT,
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        row = self._row(refresh_token.token, "refresh")
        if row is None:  # revoked between loading and exchanging it
            raise TokenError("invalid_grant", "refresh token no longer valid")
        with self.engine.begin() as conn:
            conn.execute(
                sa.update(t.oauth_token)
                .where(t.oauth_token.c.token_hash == row.token_hash)
                .values(used_at=int(time.time()))
            )
            conn.execute(
                sa.delete(t.oauth_token).where(
                    t.oauth_token.c.family == row.family, t.oauth_token.c.kind == "access"
                )
            )
        _event("refresh", client_id=client.client_id)
        return self._issue(client.client_id, scopes or refresh_token.scopes, row.family)

    async def load_access_token(self, token: str) -> AccessToken | None:
        row = self._row(token, "access")
        if row is None or row.expires_at < time.time():
            return None
        return AccessToken(
            token=token,
            client_id=row.client_id,
            scopes=row.scopes,
            expires_at=row.expires_at,
            resource=row.resource,
            subject=SUBJECT,
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        kind = "access" if isinstance(token, AccessToken) else "refresh"
        row = self._row(token.token, kind)
        if row is not None:
            self.revoke_family(row.family)
            _event("revoke", client_id=row.client_id)


def revoke_all(engine: sa.Engine) -> int:
    """Every token, at once: for a lost phone or a suspected leak (R5.9)."""
    with engine.begin() as conn:
        return conn.execute(sa.delete(t.oauth_token)).rowcount
