"""Live update events.

* `EventBus`: in-process pub/sub delivering events to asyncio queues owned by
  open SSE streams. Publishing is thread-safe (sync route handlers run in a
  threadpool). Single-process only: for several workers, replace `publish`
  with PostgreSQL NOTIFY / Redis and fan out per process.
* SQLAlchemy hooks: after every flush we inspect new/changed Message,
  Conversation and Notification rows and queue *hint* events on the session;
  they are published only after the transaction commits (dropped on rollback).

Events never contain message content - only ids/types. Clients refetch via
the normal authorized API, so the stream cannot leak anything.

Keys:
  ws:{workspace_id}    -> dashboard streams of members of that workspace
  conv:{conversation_id} -> the website visitor's widget stream
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections import defaultdict
from typing import Any, Callable

from sqlalchemy import event
from sqlalchemy.orm import Session

_PENDING = "astradesk_pending_events"


class Subscription:
    def __init__(self, bus: "EventBus", key: str, loop: asyncio.AbstractEventLoop):
        self.bus = bus
        self.key = key
        self.loop = loop
        self.queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=100)

    def _deliver(self, payload: dict) -> None:
        try:
            self.queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass  # a stalled client misses hints; its fallback refresh catches up

    def close(self) -> None:
        self.bus._remove(self)


class EventBus:
    def __init__(self, max_per_key: int = 50):
        self.max_per_key = max_per_key
        self._subs: dict[str, set[Subscription]] = defaultdict(set)
        self._lock = threading.Lock()
        # Synchronous observers (used by tests/diagnostics).
        self.listeners: list[Callable[[str, dict], None]] = []

    def subscribe(self, key: str) -> Subscription | None:
        """Must be called from inside the event loop. Returns None if the key is at capacity."""
        sub = Subscription(self, key, asyncio.get_running_loop())
        with self._lock:
            if len(self._subs[key]) >= self.max_per_key:
                return None
            self._subs[key].add(sub)
        return sub

    def _remove(self, sub: Subscription) -> None:
        with self._lock:
            subs = self._subs.get(sub.key)
            if subs is not None:
                subs.discard(sub)
                if not subs:
                    self._subs.pop(sub.key, None)

    def subscriber_count(self, key: str) -> int:
        with self._lock:
            return len(self._subs.get(key, ()))

    def publish(self, key: str, payload: dict) -> None:
        for fn in list(self.listeners):
            fn(key, payload)
        with self._lock:
            subs = list(self._subs.get(key, ()))
        for sub in subs:
            try:
                sub.loop.call_soon_threadsafe(sub._deliver, payload)
            except RuntimeError:
                sub.close()  # loop already closed


bus = EventBus()


def sse_format(event_name: str, data: Any) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


# --------------------------------------------------------------------------- ORM hooks


def _queue(session: Session, key: str, payload: dict) -> None:
    pending: dict = session.info.setdefault(_PENDING, {})
    pending[(key, json.dumps(payload, sort_keys=True))] = (key, payload)


@event.listens_for(Session, "after_flush")
def _collect(session: Session, flush_context) -> None:
    from app.models import Conversation, Message, Notification

    for obj in list(session.new) + list(session.dirty):
        if isinstance(obj, Message):
            _queue(session, f"ws:{obj.workspace_id}", {"type": "conversation.updated", "conversation_id": str(obj.conversation_id)})
            if not obj.is_private and obj.message_type in ("incoming", "outgoing"):
                _queue(session, f"conv:{obj.conversation_id}", {"type": "message"})
        elif isinstance(obj, Conversation):
            _queue(session, f"ws:{obj.workspace_id}", {"type": "conversation.updated", "conversation_id": str(obj.id)})
        elif isinstance(obj, Notification) and obj in session.new:
            _queue(session, f"ws:{obj.workspace_id}", {"type": "notification.created"})


@event.listens_for(Session, "after_commit")
def _publish(session: Session) -> None:
    pending = session.info.pop(_PENDING, None)
    if pending:
        for key, payload in pending.values():
            bus.publish(key, payload)


@event.listens_for(Session, "after_rollback")
def _discard(session: Session) -> None:
    session.info.pop(_PENDING, None)
