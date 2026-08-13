"""Minimal synchronous event bus. Used for progress reporting (dashboard,
logging) without modules needing to import each other. Not a message queue —
job-to-job data flow goes through factory.storage, not through events."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

Handler = Callable[[dict[str, Any]], None]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def on(self, event_name: str, handler: Handler) -> None:
        self._handlers[event_name].append(handler)

    def emit(self, event_name: str, payload: dict[str, Any] | None = None) -> None:
        for handler in self._handlers.get(event_name, []):
            handler(payload or {})


bus = EventBus()
