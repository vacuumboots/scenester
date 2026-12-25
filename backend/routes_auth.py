"""Auth routes: the Plex PIN flow, access-token unlock and logout."""

import hmac
import secrets
import time

import access
import config
import plex
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

router = APIRouter()


class UnlockRequest(BaseModel):
    token: str = ""


# PINs are created for a specific client and must be approved by that same
# client. Without the binding, any reachable client could start its own PIN,
# approve it with its own Plex account and overwrite the stored token — the
# "login" became a takeover. The nonce rides in an HttpOnly cookie so a caller
# who knows the PIN id (they are sequential on plex.tv) still cannot claim it.
PIN_COOKIE = "scenester_pin"
PIN_TTL = 600
PIN_MAX = 50
PINS: dict[int, tuple[str, float]] = {}


def prune_pins() -> None:
    now = time.time()
    for pin_id, (_, created) in list(PINS.items()):
        if now - created > PIN_TTL:
            PINS.pop(pin_id, None)


@router.get("/api/auth/status")
async def auth_status(request: Request):
    """Whether Plex is connected, and whether this client may talk to the API."""
    return {
        "authenticated": plex.is_authenticated(),
        "locked": bool(access.ACCESS_TOKEN) and not access.request_authorized(request),
        "access_token_required": bool(access.ACCESS_TOKEN),
        "version": config.APP_VERSION,
    }


@router.post("/api/auth/unlock")
async def auth_unlock(body: UnlockRequest, request: Request, response: Response):
    """Exchange the access token for a cookie, so the browser sends it automatically."""
    if not access.ACCESS_TOKEN:
        return {"ok": True, "required": False}
    # Compare digests, not strings: a length- and time-varying comparison leaks
    # the token one character at a time to anyone who can measure it.
    if not body.token or not hmac.compare_digest(body.token.strip(), access.ACCESS_TOKEN):
        raise HTTPException(status_code=401, detail="wrong access token")
    response.set_cookie(
        access.ACCESS_COOKIE,
        access.access_cookie_value(),
        max_age=access.ACCESS_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=access.is_https(request),
        path="/",
    )
    return {"ok": True, "required": True}


@router.post("/api/auth/pin")
async def auth_create_pin(request: Request, response: Response):
    """Start the Plex OAuth PIN flow.

    Returns a code the user enters at https://plex.tv/link."""
    try:
        pin = await plex.create_pin()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex.tv error: {e}")

    prune_pins()
    if len(PINS) >= PIN_MAX:
        # Drop the oldest rather than growing without bound; a PIN that has
        # fallen off the map can still be re-created by the client.
        PINS.pop(min(PINS, key=lambda k: PINS[k][1]), None)
    nonce = secrets.token_urlsafe(24)
    PINS[pin["id"]] = (nonce, time.time())
    response.set_cookie(
        PIN_COOKIE,
        f"{pin['id']}.{nonce}",
        max_age=PIN_TTL,
        httponly=True,
        samesite="lax",
        secure=access.is_https(request),
        path="/",
    )
    return pin


@router.get("/api/auth/pin/{pin_id}")
async def auth_check_pin(pin_id: int, request: Request):
    """Check whether the user has approved the PIN at plex.tv/link.

    Only the client that created the PIN may collect its token."""
    prune_pins()
    entry = PINS.get(pin_id)
    supplied = request.cookies.get(PIN_COOKIE, "")
    expected = f"{pin_id}.{entry[0]}" if entry else ""
    if not expected or not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=403,
            detail="this Plex PIN was not started by this client",
        )
    try:
        result = await plex.check_pin(pin_id)
        if result.get("status") == "done":
            PINS.pop(pin_id, None)
        return result
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex.tv error: {e}")


@router.post("/api/auth/logout")
async def auth_logout(response: Response):
    """Clear the stored Plex token (and this client's access cookie)."""
    plex.clear_token()
    response.delete_cookie(access.ACCESS_COOKIE, path="/")
    return {"authenticated": False}
