"""The phone as one more allowlisted OAuth client (ADR 0009).

It gets what every client gets: a pinned metadata document, exact redirect matching, PKCE and
Google sign-in for the owner only. The document is ours, so it is built from the public URL
instead of pinned from a third party, and served at its own client ID. The redirect is an App Link:
Android hands it only to an app signed with a certificate listed in assetlinks.json. Without a
configured certificate the phone is not a client at all.
"""

import html
from typing import Any
from urllib.parse import urlsplit

from health_planner.config import AuthSettings

PACKAGE = "com.xmglord.healthplanner"
CLIENT_PATH = "/clients/android.json"
CALLBACK_PATH = "/app/callback"


def client_id(auth: AuthSettings) -> str:
    return f"{auth.public_url}{CLIENT_PATH}"


def client_document(auth: AuthSettings) -> dict[str, Any]:
    return {
        "client_id": client_id(auth),
        "client_name": "Health Planner for Android",
        "client_uri": auth.public_url,
        "grant_types": ["authorization_code", "refresh_token"],
        "redirect_uris": [f"{auth.public_url}{CALLBACK_PATH}"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }


def asset_links(auth: AuthSettings) -> list[dict[str, Any]]:
    """What makes the redirect an App Link: which app, by certificate, may open it."""
    return [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": PACKAGE,
                "sha256_cert_fingerprints": list(auth.android_cert_sha256),
            },
        }
    ]


def callback_body(auth: AuthSettings, query: str) -> str:
    """Shown only when Android did not open the app by itself. The button names the package, so no
    other app can take the link, and the code in it is useless without the app's PKCE verifier."""
    host = urlsplit(auth.public_url).netloc  # never the request's Host, which a client writes
    target = f"intent://{host}{CALLBACK_PATH}?{query}#Intent;scheme=https;package={PACKAGE};end"
    return (
        "<h1>Signed in</h1><p>Go back to the app to finish.</p>"
        f'<a class="button" href="{html.escape(target)}">Open Health Planner</a>'
    )
