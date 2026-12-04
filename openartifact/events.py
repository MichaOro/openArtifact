"""The in-process bus of the server-sent events: it lives in the core since ADR-131, addendum 30 (``openartifact_core/events.py``).

This module keeps the old import path for the callers of distribution 0. The bus is on ``app.state.event_bus`` (the service of the
same name); it fans every published event out to all connected SSE clients and is process-local (arc42 chapter 11).
"""

from __future__ import annotations

from openartifact_core.events import Event, EventBus, event_stream

__all__ = ["Event", "EventBus", "event_stream"]
