"""Reusable Server-Sent Events response.

Wrap any async generator: yield a str to stream text, or a dict to send a custom
event (it must have a "type" key). The stream always ends with {"type": "done"}.
The frontend reads these events with `streamEvents` / `useStream`.
"""

import json
import logging
from collections.abc import AsyncIterator

from fastapi.responses import StreamingResponse

log = logging.getLogger(__name__)


def _event(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


async def _encode(events: AsyncIterator[str | dict]) -> AsyncIterator[str]:
    try:
        async for e in events:
            yield _event({"type": "token", "text": e} if isinstance(e, str) else e)
    except Exception as e:
        # Headers are already sent, so errors must travel inside the stream.
        log.exception("stream failed")
        yield _event({"type": "error", "message": str(e)})
    yield _event({"type": "done"})


def sse_response(events: AsyncIterator[str | dict]) -> StreamingResponse:
    return StreamingResponse(
        _encode(events),
        media_type="text/event-stream",
        # no-transform / X-Accel-Buffering stop proxies from buffering the stream.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
