"""
Structured logging: one JSON object per line on stdout.

`docker logs` is the only trace this app has, and a free-form line cannot be
grepped by job, route or request. stdlib only. `request_id` and `route` are
bound into a ContextVar by the request middleware, and `asyncio.create_task`
copies the context, so an encode started by a request keeps that request's id
for its whole life.
"""

import contextvars
import json
import time

import config

_LOG_LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40}
LOG_LEVEL = str(config.env("LOG_LEVEL", "info")).lower()
LOG_THRESHOLD = _LOG_LEVELS.get(LOG_LEVEL, 20)
_log_context: contextvars.ContextVar = contextvars.ContextVar("log_context", default=None)


def bind_log_context(**fields) -> contextvars.Token:
    """Merge fields into the ambient log context (request_id, route)."""
    ctx = dict(_log_context.get() or {})
    ctx.update({k: v for k, v in fields.items() if v is not None})
    return _log_context.set(ctx)


def reset_log_context(token: contextvars.Token) -> None:
    _log_context.reset(token)


def log(event: str, level: str = "info", **fields) -> None:
    """Emit one JSON line. Unknown kwargs become fields; None values are dropped."""
    if _LOG_LEVELS.get(level, 20) < LOG_THRESHOLD:
        return
    record = {"ts": round(time.time(), 3), "level": level, "event": event,
              "version": config.APP_VERSION}
    record.update(_log_context.get() or {})
    record.update({k: v for k, v in fields.items() if v is not None})
    try:
        line = json.dumps(record, default=str, separators=(",", ":"))
    except (TypeError, ValueError):
        # A log line must never be the thing that breaks the request that was
        # being logged.
        line = json.dumps({"ts": record["ts"], "level": level, "event": event,
                           "note": "unserialisable fields dropped"})
    print(line, flush=True)
