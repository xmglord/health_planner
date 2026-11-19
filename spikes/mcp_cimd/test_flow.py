"""Scripted OAuth client for the CIMD spike, run inside the app container before going public.

It serves its own client metadata documents on http://127.0.0.1:9000, which the server
fetches only when started with CIMD_ALLOW_HTTP_LOOPBACK=1 and CIMD_ALLOWLIST naming them.

    docker compose -f compose.yaml -f compose.test.yaml up -d --build app
    docker compose -f compose.yaml -f compose.test.yaml exec app python test_flow.py

Exit status 0 means every check passed.
"""

import base64
import hashlib
import json
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import httpx2

BASE = "http://127.0.0.1:8000"
PUBLIC_URL = os.environ["PUBLIC_URL"].rstrip("/")
RESOURCE = f"{PUBLIC_URL}/mcp"
PASSWORD = os.environ["SPIKE_PASSWORD"]

DOCS_BASE = "http://127.0.0.1:9000"
GOOD = f"{DOCS_BASE}/good.json"
MISMATCH = f"{DOCS_BASE}/mismatch.json"
SECRET = f"{DOCS_BASE}/secret.json"
UNLISTED = f"{DOCS_BASE}/unlisted.json"

DOCUMENTS = {
    "/good.json": {
        "client_id": GOOD,
        "client_name": "Scripted test client",
        "redirect_uris": ["http://127.0.0.1/callback", "https://example.test/cb"],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
    },
    "/mismatch.json": {"client_id": f"{DOCS_BASE}/other.json", "redirect_uris": ["http://127.0.0.1/callback"]},
    "/secret.json": {
        "client_id": SECRET,
        "redirect_uris": ["http://127.0.0.1/callback"],
        "token_endpoint_auth_method": "client_secret_post",
    },
    "/unlisted.json": {"client_id": UNLISTED, "redirect_uris": ["http://127.0.0.1/callback"]},
}
fetched: list[str] = []


class DocHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        fetched.append(self.path)
        doc = DOCUMENTS.get(self.path)
        body = json.dumps(doc or {}).encode()
        self.send_response(200 if doc else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


failures: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if not ok and detail != "" else ""))
    if not ok:
        failures.append(name)


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorize(http: httpx2.Client, client_id: str, redirect_uri: str, resource: str = RESOURCE, challenge: str = "x"):
    return http.get(
        f"{BASE}/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "st4te",
            "scope": "health",
            "resource": resource,
        },
    )


def full_login(http: httpx2.Client, redirect_uri: str, resource: str = RESOURCE) -> tuple[str, str, dict]:
    verifier, challenge = pkce()
    resp = authorize(http, GOOD, redirect_uri, resource, challenge)
    assert resp.status_code == 302, (resp.status_code, resp.text)
    request_id = parse_qs(urlsplit(resp.headers["location"]).query)["request"][0]
    resp = http.post(f"{BASE}/login", data={"request": request_id, "password": PASSWORD})
    assert resp.status_code == 302, (resp.status_code, resp.text)
    query = parse_qs(urlsplit(resp.headers["location"]).query)
    return verifier, query["code"][0], query


def token(http: httpx2.Client, **form: str) -> httpx2.Response:
    return http.post(f"{BASE}/token", data={"client_id": GOOD, **form})


def call_mcp(http: httpx2.Client, access: str | None) -> httpx2.Response:
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if access:
        headers["Authorization"] = f"Bearer {access}"
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
    }
    return http.post(f"{BASE}/mcp", headers=headers, json=body)


def main() -> int:
    docs = HTTPServer(("127.0.0.1", 9000), DocHandler)
    threading.Thread(target=docs.serve_forever, daemon=True).start()
    http = httpx2.Client(follow_redirects=False, timeout=10)

    meta = http.get(f"{BASE}/.well-known/oauth-authorization-server").json()
    check("metadata advertises CIMD", meta.get("client_id_metadata_document_supported") is True, meta)
    check("metadata advertises auth method none", "none" in meta.get("token_endpoint_auth_methods_supported", []), meta)
    check("metadata has no registration_endpoint", "registration_endpoint" not in meta, meta)
    check("metadata advertises iss", meta.get("authorization_response_iss_parameter_supported") is True, meta)
    prm = http.get(f"{BASE}/.well-known/oauth-protected-resource/mcp").json()
    check("issuer is exactly the public URL", meta.get("issuer") == PUBLIC_URL, meta.get("issuer"))
    check("resource metadata names the same issuer", prm.get("authorization_servers") == [PUBLIC_URL], prm)
    check("POST /register is gone", http.post(f"{BASE}/register", json={}).status_code in (404, 405))

    resp = call_mcp(http, None)
    check("unauthenticated /mcp gets 401 with resource_metadata", resp.status_code == 401
          and "resource_metadata" in resp.headers.get("www-authenticate", ""), resp.status_code)

    fetched.clear()
    resp = authorize(http, UNLISTED, "http://127.0.0.1:5555/callback")
    check("unlisted client is refused", resp.status_code == 400, resp.status_code)
    check("unlisted client document is never fetched", "/unlisted.json" not in fetched, fetched)
    check("mismatched client_id in document is refused",
          authorize(http, MISMATCH, "http://127.0.0.1:5555/callback").status_code == 400)
    check("document with a client secret is refused",
          authorize(http, SECRET, "http://127.0.0.1:5555/callback").status_code == 400)
    check("redirect not in document is refused",
          authorize(http, GOOD, "https://evil.test/cb").status_code == 400)
    check("loopback redirect with another path is refused",
          authorize(http, GOOD, "http://127.0.0.1:5555/other").status_code == 400)
    check("loopback redirect on another host is refused",
          authorize(http, GOOD, "http://localhost:5555/callback").status_code == 400)

    fetched.clear()
    verifier, code, query = full_login(http, "http://127.0.0.1:49152/callback")
    check("loopback redirect on an arbitrary port is accepted", bool(code))
    check("authorization response carries iss", query.get("iss") == [PUBLIC_URL], query)
    check("authorization response carries state", query.get("state") == ["st4te"], query)

    resp = token(http, grant_type="authorization_code", code=code, redirect_uri="http://127.0.0.1:49152/callback",
                 code_verifier="wrong" + verifier, resource=RESOURCE)
    check("wrong PKCE verifier is refused", resp.status_code == 400, resp.text)

    verifier, code, _ = full_login(http, "https://example.test/cb")
    resp = token(http, grant_type="authorization_code", code=code, redirect_uri="https://example.test/cb",
                 code_verifier=verifier, resource=RESOURCE)
    check("code exchange as a public client", resp.status_code == 200, resp.text)
    tokens = resp.json()
    check("token endpoint reuses the cached document", "/good.json" not in fetched, fetched)

    check("valid token reaches /mcp", call_mcp(http, tokens["access_token"]).status_code == 200)

    resp = token(http, grant_type="refresh_token", refresh_token=tokens["refresh_token"], resource=RESOURCE)
    check("refresh succeeds", resp.status_code == 200, resp.text)
    rotated = resp.json()
    check("refresh token rotates", rotated.get("refresh_token") not in (None, tokens["refresh_token"]))
    resp = token(http, grant_type="refresh_token", refresh_token=tokens["refresh_token"], resource=RESOURCE)
    check("reused refresh token gets invalid_grant", resp.status_code == 400
          and resp.json().get("error") == "invalid_grant", resp.text)
    check("old access token stops working", call_mcp(http, tokens["access_token"]).status_code == 401)

    verifier, code, _ = full_login(http, "https://example.test/cb", resource="https://other.test/mcp")
    resp = token(http, grant_type="authorization_code", code=code, redirect_uri="https://example.test/cb",
                 code_verifier=verifier, resource="https://other.test/mcp")
    other = resp.json().get("access_token") if resp.status_code == 200 else None
    # The SDK issues the token (the resource is not checked at /authorize or /token), so the
    # check is that the resource server refuses it.
    check("token for another audience is issued", other is not None, resp.status_code)
    check("token for another audience is rejected at /mcp", other is not None and call_mcp(http, other).status_code == 401)

    print(f"\n{len(failures)} failure(s)" if failures else "\nall checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
