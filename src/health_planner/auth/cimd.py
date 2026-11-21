"""Client registration through Client ID Metadata Documents only (ADR 0005, R5.2, R5.3).

A client ID is the URL of its metadata document. The server never fetches one: the documents of
the allowlisted clients are pinned in `claude_clients.json`, validated at startup, and refreshed
by `scripts/refresh_client_documents.py` from a machine that `claude.ai` does not challenge
(ADR 0005, amendment of 2026-11-20). Any other client ID is refused and logged.
"""

import ipaddress
import json
import logging
from collections.abc import Mapping
from importlib import resources
from typing import Any
from urllib.parse import urlsplit

from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull
from pydantic import AnyUrl, ValidationError

log = logging.getLogger("health_planner.auth")

SCOPE = "health"
PINNED_DOCUMENTS = "claude_clients.json"
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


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


def check_client_id_url(client_id: str) -> None:
    """Shape rules for a client ID that is a metadata URL."""
    parts = urlsplit(client_id)
    if parts.scheme != "https":
        raise CimdError("client_id must be an https URL")
    if not parts.path or parts.path == "/":
        raise CimdError("client_id must have a path")
    if parts.fragment or parts.username or parts.password:
        raise CimdError("client_id must not have a fragment or credentials")
    if any(segment in (".", "..") for segment in parts.path.split("/")):
        raise CimdError("client_id must not have dot segments")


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


def parse_document(client_id: str, document: Any) -> CimdClient:
    """Validate one client metadata document and build the client it describes."""
    check_client_id_url(client_id)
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
        return CimdClient(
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


def load_pinned_documents() -> dict[str, Any]:
    """The pinned documents shipped with the package, keyed by client ID."""
    text = resources.files(__package__).joinpath(PINNED_DOCUMENTS).read_text(encoding="utf-8")
    documents = json.loads(text)
    if not isinstance(documents, dict):
        raise CimdError(f"{PINNED_DOCUMENTS} must map client IDs to documents")
    return documents


class CimdRegistry:
    """The allowlist is the set of pinned documents; an invalid one stops the server at startup."""

    def __init__(self, documents: Mapping[str, Any]) -> None:
        self.clients = {cid: parse_document(cid, doc) for cid, doc in documents.items()}

    def get(self, client_id: str) -> CimdClient | None:
        client = self.clients.get(client_id)
        if client is None:
            log.info(
                json.dumps(
                    {"event": "client_rejected", "client_id": client_id, "reason": "not allowed"}
                )
            )
        return client
