"""
The HTTP middleware: access gate, request body limit, per-request timing.

Registered in main.py in that order, outer to inner, so timing wraps the gate
(401s are timed and logged too), the body limit sits above the parser it
protects, and the gate rejects before any handler runs.
"""

import time
import uuid

import access
import config
import eventlog
import metrics
from fastapi import Request
from fastapi.responses import JSONResponse


async def access_gate(request: Request, call_next):
    path = request.url.path
    if (
        access.ACCESS_TOKEN
        and path.startswith("/api/")
        and path not in access.OPEN_API_PATHS
        and not access.request_authorized(request)
    ):
        return JSONResponse(
            {"detail": "access token required", "locked": True},
            status_code=401,
        )
    return await call_next(request)


# ── Request body limit ───────────────────────────────────────────────────
#
# `POST /api/clip` deserialised whatever it was handed and only then checked the
# twelve-range cap, so a 200 MB body was parsed before anything said no. This
# caps it at the edge, before the parser sees it.


class BodyLimitMiddleware:
    """Reject an oversized request body before it reaches the app.

    Pure ASGI rather than BaseHTTPMiddleware because the check is on the bytes:
    a chunked body carries no Content-Length, so the declared size is a fast path
    and the streamed size is enforced as well. The body that survives is buffered
    and replayed, which is safe here because every limited endpoint takes a small
    JSON document and none of them stream a request body.
    """

    def __init__(self, app, max_bytes: int = config.MAX_REQUEST_BYTES,
                 paths: tuple = ("/api/clip",)):
        self.app = app
        self.max_bytes = max_bytes
        self.paths = paths

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope.get("method") not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if not any(path.startswith(prefix) for prefix in self.paths):
            return await self.app(scope, receive, send)

        for key, value in scope.get("headers", []):
            if key == b"content-length":
                try:
                    if int(value) > self.max_bytes:
                        return await self._reject(send)
                except ValueError:
                    pass

        chunks: list[bytes] = []
        seen = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            body = message.get("body", b"")
            seen += len(body)
            if seen > self.max_bytes:
                return await self._reject(send)
            chunks.append(body)
            if not message.get("more_body", False):
                break

        buffered = b"".join(chunks)
        replayed = False

        async def _replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": buffered,
                        "more_body": False}
            return await receive()

        return await self.app(scope, _replay, send)

    async def _reject(self, send):
        body = ('{"detail":"request body too large (limit %d bytes)"}'
                % self.max_bytes).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


async def time_requests(request: Request, call_next):
    """Time every request by route and give it an id.

    Added after the gate, so 401s are timed and logged too. The id is honoured
    from `X-Request-ID` when a client or proxy supplies one, echoed back on the
    response, and bound into the log context: an encode started by this request
    inherits it, so one grep returns the request and its encode together.
    """
    started = time.perf_counter()
    route = metrics.route_label(request.url.path)
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    token = eventlog.bind_log_context(request_id=request_id, route=route)
    try:
        response = await call_next(request)
        elapsed = time.perf_counter() - started
        metrics.met_hist(metrics.MET_HTTP, route, metrics.Q_BUCKETS).observe(elapsed)
        metrics.met_inc(metrics.MET_HTTP_TOTAL, (route, response.status_code))
        response.headers["X-Request-ID"] = request_id
        # Static assets are the bulk of the traffic and tell you nothing; one
        # line per request would bury the encode and beat lines that matter.
        if route != "/static":
            eventlog.log("request", method=request.method, status=response.status_code,
                ms=round(elapsed * 1000, 1))
        return response
    except Exception as e:
        eventlog.log("request.failed", level="error", method=request.method,
            status=500, error=f"{type(e).__name__}: {e}",
            ms=round((time.perf_counter() - started) * 1000, 1))
        raise
    finally:
        eventlog.reset_log_context(token)
