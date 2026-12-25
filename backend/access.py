"""
The shared-secret API gate: one token, compared in constant time.

A reverse proxy cannot do this for us: Caddy terminates TLS for twenty-odd apps
on one domain, so the gate belongs in the app. The token is accepted as either
a header (scripts, curl) or a cookie (the browser, set once by
/api/auth/unlock). Unset means OFF, deliberately: `docker run` with no extra
configuration keeps behaving exactly as it did.
"""

import hashlib
import hmac

import config
from fastapi import Request

ACCESS_TOKEN = config.env("ACCESS_TOKEN") or ""
ACCESS_COOKIE = "scenester_access"
ACCESS_HEADER = "x-scenester-token"
ACCESS_MAX_AGE = 30 * 86400
# Open paths: the UI has to be able to ask "am I locked?" and to submit the
# token, otherwise there is no way in. Everything else under /api/ is gated,
# including media streaming, clip download and delete.
OPEN_API_PATHS = {"/api/auth/status", "/api/auth/unlock"}


def access_cookie_value() -> str:
    """Derive the cookie from the secret so the cookie is not the secret.

    Rotating SCENESTER_ACCESS_TOKEN invalidates every issued cookie for free.
    """
    return hashlib.sha256(("scenester-access:" + ACCESS_TOKEN).encode()).hexdigest()


def is_https(request: Request) -> bool:
    """True when the browser reached us over TLS.

    Behind Caddy the app itself sees plain http, so the scheme has to come from
    the proxy header — otherwise the Secure flag is never set on a public URL
    and the cookie travels on any http request to the same host.
    """
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    return forwarded == "https" or request.url.scheme == "https"


def request_authorized(request: Request) -> bool:
    if not ACCESS_TOKEN:
        return True
    supplied = request.headers.get(ACCESS_HEADER, "")
    if supplied and hmac.compare_digest(supplied, ACCESS_TOKEN):
        return True
    cookie = request.cookies.get(ACCESS_COOKIE, "")
    return bool(cookie) and hmac.compare_digest(cookie, access_cookie_value())
