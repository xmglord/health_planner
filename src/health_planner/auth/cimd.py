"""Client registration through Client ID Metadata Documents only (ADR 0005, R5.2, R5.3).

A client ID is the URL of its metadata document. Only IDs on the allowlist are fetched; any other
is refused before a request leaves the server. Ported from spikes/mcp_cimd.
"""

import ipaddress
import json
import logging
import re
import time
from urllib.parse import urlsplit

import httpx2
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull
from pydantic import AnyUrl, ValidationError

log = logging.getLogger("health_planner.auth")

SCOPE = "health"
FETCH_TIMEOUT_S = 3.0
MAX_DOCUMENT_BYTES = 64 * 1024
MAX_CACHE_S = 3600
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_AGE = re.compile(r"(?:^|,)\s*max-age=(\d+)", re.IGNORECASE)


class CimdError(Exception):
    pass


def is_loopback(host: str | None) -> bool:
    if host is None:
        return False
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_client_id_url(client_id: str, allow_http_loopback: bool) -> None:
    """Shape rules for a client ID that is a metadata URL."""
    parts = urlsplit(client_id)
    http_ok = allow_http_loopback and parts.scheme == "http" and is_loopback(parts.hostname)
    if parts.scheme != "https" and not http_ok:
        raise CimdError("client_id must be an https URL")
    if not parts.path or parts.path == "/":
        raise CimdError("client_id must have a path")
    if parts.fragment or parts.username or parts.password:
        raise CimdError("client_id must not have a fragment or credentials")
    if any(segment in (".", "..") for segment in parts.path.split("/")):
        raise CimdError("client_id must not have dot segments")


def cache_seconds(cache_control: str | None) -> int:
    """Honour the document's max-age, never longer than an hour (R5.3)."""
    if cache_control is None or "no-store" in cache_control.lower():
        return 0
    match = MAX_AGE.search(cache_control)
    return min(int(match.group(1)), MAX_CACHE_S) if match else 0


class CimdClient(OAuthClientInformationFull):
    """Exact redirect matching, except that a loopback URI matches on any port (RFC 8252 §7.3)."""

    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        if redirect_uri is None:
            return super().validate_redirect_uri(redirect_uri)
        if self.redirect_uris and redirect_uri in self.redirect_uris:
            return redirect_uri
        requested = urlsplit(str(redirect_uri))
        if requested.scheme == "http" and is_loopback(requested.hostname):
            for allowed in self.redirect_uris or []:
                registered = urlsplit(str(allowed))
                if (registered.scheme, registered.hostname, registered.path or "/") == (
                    requested.scheme,
                    requested.hostname,
                    requested.path or "/",
                ):
                    return redirect_uri
        log.info(json.dumps({"event": "redirect_rejected", "client_id": self.client_id}))
        raise InvalidRedirectUriError(
            f"Redirect URI '{redirect_uri}' is not in the client's document"
        )


class CimdRegistry:
    def __init__(
        self,
        allowlist: tuple[str, ...],
        http: httpx2.AsyncClient,
        allow_http_loopback: bool = False,
    ) -> None:
        self.allowlist = frozenset(allowlist)
        self.http = http
        self.allow_http_loopback = allow_http_loopback
        self.cache: dict[str, tuple[float, CimdClient]] = {}

    async def get(self, client_id: str) -> CimdClient | None:
        cached = self.cache.get(client_id)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        if client_id not in self.allowlist:
            log.info(
                json.dumps(
                    {"event": "client_rejected", "client_id": client_id, "reason": "not allowed"}
                )
            )
            return None
        try:
            check_client_id_url(client_id, self.allow_http_loopback)
            client, max_age = await self._fetch(client_id)
        except (CimdError, httpx2.HTTPError) as exc:
            reason = f"{type(exc).__name__}: {exc}"
            log.info(
                json.dumps({"event": "client_rejected", "client_id": client_id, "reason": reason})
            )
            return None
        if max_age:
            self.cache[client_id] = (time.monotonic() + max_age, client)
        return client

    def cached(self, client_id: str) -> CimdClient | None:
        entry = self.cache.get(client_id)
        return entry[1] if entry else None

    async def _fetch(self, client_id: str) -> tuple[CimdClient, int]:
        async with self.http.stream(
            "GET", client_id, timeout=FETCH_TIMEOUT_S, follow_redirects=False
        ) as response:
            if response.status_code != 200:
                raise CimdError(f"metadata document returned HTTP {response.status_code}")
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_DOCUMENT_BYTES:
                    raise CimdError("metadata document too large")
            max_age = cache_seconds(response.headers.get("cache-control"))
        try:
            document = json.loads(body)
        except ValueError as exc:
            raise CimdError("metadata document is not JSON") from exc
        if not isinstance(document, dict):
            raise CimdError("metadata document is not a JSON object")
        if document.get("client_id") != client_id:
            raise CimdError("document client_id does not match its URL")
        if "client_secret" in document or "client_secret_expires_at" in document:
            raise CimdError("document must not carry a client secret")
        if document.get("token_endpoint_auth_method", "none") != "none":
            raise CimdError("only the 'none' token endpoint auth method is supported")
        if not document.get("redirect_uris"):
            raise CimdError("document has no redirect_uris")
        try:
            client = CimdClient(
                client_id=client_id,
                client_name=document.get("client_name"),
                redirect_uris=document["redirect_uris"],
                token_endpoint_auth_method="none",  # noqa: S106 - an OAuth method name
                grant_types=["authorization_code", "refresh_token"],
                response_types=["code"],
                scope=SCOPE,  # the server decides the scope; a document cannot widen it
            )
        except ValidationError as exc:
            raise CimdError(f"document fields invalid: {exc.errors()[0]['msg']}") from exc
        return client, max_age
