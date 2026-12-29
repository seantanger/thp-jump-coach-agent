"""What a run is doing, reported while it works: the coach's words as they are written, and one line per step.

A caller listens with `reporting(sink)`; without one, reports go nowhere. A context variable, so a run's reports reach
only its own listener (LangGraph's threads inherit the context)."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable

Sink = Callable[[str, str], None]  # (kind, text); kind is "text" (the coach's answer) or "step"
_sink: ContextVar[Sink | None] = ContextVar("progress_sink", default=None)


@contextmanager
def reporting(sink: Sink):
    token = _sink.set(sink)
    try:
        yield
    finally:
        _sink.reset(token)


def report(text: str, kind: str = "step") -> None:
    if sink := _sink.get():
        sink(kind, text)
