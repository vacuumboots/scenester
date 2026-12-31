"""GET /api/quotes: search subtitle lines across every film in the library."""

import asyncio

import quotes
from fastapi import APIRouter, HTTPException

router = APIRouter()


@router.get("/api/quotes")
async def search_quotes(q: str = ""):
    """Search subtitle lines across every movie in the library.

    The scan walks a large library of subtitle lines in pure Python, so it runs in a worker
    thread: doing it inline blocked the whole event loop (every other request,
    including an in-flight video stream) for the length of the search. Queries
    shorter than two characters are refused outright — "e" or "a" matches
    everything and costs a full scan to reach the cap.
    """
    if len((q or "").strip()) < 2:
        return {"matches": [], "truncated": False, "note": "type at least 2 characters"}
    if quotes.QUOTE_STORE_SQLITE:
        ready = await quotes.get_quote_store()
        if not ready:
            raise HTTPException(status_code=502, detail="Subtitle index unavailable")
        matches = await asyncio.to_thread(quotes.sqlite_quote_search, q)
        return {"matches": matches, "truncated": len(matches) >= quotes.QUOTE_MAX_MATCHES}
    index = await quotes.get_quote_index()
    if index is None:
        raise HTTPException(status_code=502, detail="Subtitle index unavailable")
    matches = await asyncio.to_thread(quotes.search_quote_index, index, q)
    return {
        "matches": matches,
        "truncated": len(matches) >= quotes.QUOTE_MAX_MATCHES,
    }
