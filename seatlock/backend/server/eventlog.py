"""Structured event log: Python `logging` -> JSON Lines, plus a live feed to the dispatcher.

Every event carries the Lamport timestamp, the server ID and (when relevant) the seat,
so the admin dashboard and the analysis scripts can rebuild a Lamport-ordered history:

    [ts 42] S2 MUTEX_REQUEST A-14 · [ts 43] S1 MUTEX_OK A-14 · [ts 45] S2 BOOKED A-14
"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import os
import time
from typing import TYPE_CHECKING, Any

import httpx

from common import config

if TYPE_CHECKING:
    from .node import Node

# Events that are too chatty for the console (they still go to the JSONL file).
QUIET_EVENTS = {"SEAT", "REPLICATE"}


class _JsonLinesFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(getattr(record, "seatlock_event", {"msg": record.getMessage()}), default=str)


class _ConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ev = getattr(record, "seatlock_event", None)
        if not ev:
            return record.getMessage()
        return f"[ts {ev['ts']:>5}] S{ev['server']} {ev['event']:<18} {ev.get('msg') or ''}"


class EventLog:
    def __init__(self, node: "Node") -> None:
        self.node = node
        self.recent: collections.deque[dict] = collections.deque(maxlen=1000)
        self._outbox: list[dict] = []
        self._client: httpx.AsyncClient | None = None

        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.path = config.LOG_DIR / f"server_{node.id}.jsonl"
        self.logger = logging.getLogger(f"seatlock.server{node.id}")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        if not self.logger.handlers:
            fh = logging.FileHandler(self.path, encoding="utf-8")
            fh.setFormatter(_JsonLinesFormatter())
            self.logger.addHandler(fh)
            if os.getenv("SEATLOCK_CONSOLE_EVENTS", "1") == "1":
                sh = logging.StreamHandler()
                sh.setFormatter(_ConsoleFormatter())
                sh.addFilter(lambda r: getattr(r, "seatlock_event", {}).get("event") not in QUIET_EVENTS)
                self.logger.addHandler(sh)

    def log(self, event: str, msg: str = "", *, ts: int | None = None,
            show_id: str | None = None, seat: str | None = None, **detail: Any) -> dict:
        """Record one event. `ts` defaults to a fresh clock tick (a local event)."""
        note = msg or event
        op = "send" if detail.get("to") is not None else None  # e.g. MUTEX_REQUEST: the tick stamps a message
        if ts is None:
            ts = self.node.clock.tick(note, op=op or "local", event=event, seat=seat)
        else:
            self.node.clock.label(ts, note, op=op, event=event, seat=seat)
        record = {
            "ts": ts,
            "wall": round(time.time(), 4),
            "server": self.node.id,
            "event": event,
            "msg": msg,
            "show_id": show_id,
            "seat": seat,
        }
        if detail:
            record.update(detail)
        self.logger.info(msg, extra={"seatlock_event": record})
        self.recent.append(record)
        if len(self._outbox) < 5000:
            self._outbox.append(record)
        return record

    async def flush_loop(self) -> None:
        """Push buffered events to the dispatcher every 250 ms (fire-and-forget)."""
        self._client = httpx.AsyncClient(timeout=2.0)
        try:
            while True:
                await asyncio.sleep(0.25)
                if not self._outbox:
                    continue
                batch, self._outbox = self._outbox, []
                try:
                    await self._client.post(f"{config.DISPATCHER_URL}/internal/events",
                                            json={"server": self.node.id, "events": batch})
                except httpx.HTTPError:
                    pass  # dispatcher not running: events stay in the JSONL file
        finally:
            await self._client.aclose()
