"""Langfuse tracing. Every helper is a no-op when Langfuse is not configured, so the agent never depends on it."""

import logging
import os
from contextlib import contextmanager

log = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))


def _client():
    from langfuse import get_client

    return get_client()


class _Null:
    def update(self, **_):
        return self

    def score_trace(self, **_):
        pass

    def score(self, **_):
        pass


@contextmanager
def trace(name: str, *, session_id: str, user_id: str, request_id: str, tags: list[str], input=None, metadata=None):
    """Root span for one request; session/user/tags propagate to every child span."""
    if not enabled():
        yield _Null()
        return
    from langfuse import propagate_attributes

    with propagate_attributes(session_id=session_id, user_id=user_id, tags=tags, trace_name=name,
                              metadata={"request_id": request_id, **(metadata or {})}):
        with _client().start_as_current_observation(name=name, as_type="agent", input=input) as root:
            yield root


@contextmanager
def span(name: str, as_type: str = "span", **kwargs):
    if not enabled():
        yield _Null()
        return
    with _client().start_as_current_observation(name=name, as_type=as_type, **kwargs) as s:
        yield s


def current_trace_id() -> str | None:
    return _client().get_current_trace_id() if enabled() else None


def trace_url(trace_id: str | None) -> str | None:
    if not (enabled() and trace_id):
        return None
    try:
        return _client().get_trace_url(trace_id=trace_id)
    except Exception:  # a missing link must never fail a request
        log.warning("could not build trace url", exc_info=True)
        return None


def flush():
    if enabled():
        _client().flush()
