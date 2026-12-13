"""WebSocket hub: fan-out of live updates to the customer app and admin dashboard.

Clients connect to /ws?topics=seats,servers,events,load,election,results
(no `topics` = everything). Messages are JSON objects with a "type" field:

  {"type": "hello",    ...initial snapshot...}
  {"type": "seats",    "updates": [{show_id, seat_id, state, customer_id, hold_id, ts}]}
  {"type": "servers",  "servers": [...status cards...], "coordinator": 3, "primary": 1, "backup": 2}
  {"type": "events",   "events": [{ts, server, event, msg, seat, ...}]}
  {"type": "election", "events": [...ELECTION*/COORDINATOR events...]}
  {"type": "load",     "sample": {"t": ..., "servers": {"1": {"completed": n, "inflight": n}}, "queued": n}}
  {"type": "retry",    "request_id": ..., "failed_server": 2, "attempt": 2}
  {"type": "rush",     "status": "running" | "done", ...}
  {"type": "measurement", ...}
"""
from __future__ import annotations

import asyncio
import json

from fastapi import WebSocket

ALL_TOPICS = {"seats", "servers", "events", "election", "load", "retry", "rush", "measurement", "settings", "failover"}


class Hub:
    def __init__(self) -> None:
        self.clients: dict[WebSocket, set[str]] = {}
        self.queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue(maxsize=10000)

    def subscribe(self, ws: WebSocket, topics: set[str]) -> None:
        self.clients[ws] = topics or set(ALL_TOPICS)

    def unsubscribe(self, ws: WebSocket) -> None:
        self.clients.pop(ws, None)

    def publish(self, topic: str, message: dict) -> None:
        """Non-blocking: queue a message for every client subscribed to `topic`."""
        if not self.clients:
            return
        try:
            self.queue.put_nowait((topic, json.dumps(message, default=str)))
        except asyncio.QueueFull:
            pass  # slow consumers: drop rather than block booking traffic

    async def run(self) -> None:
        while True:
            topic, text = await self.queue.get()
            for ws, topics in list(self.clients.items()):
                if topic not in topics:
                    continue
                try:
                    await asyncio.wait_for(ws.send_text(text), timeout=2.0)
                except Exception:
                    self.unsubscribe(ws)
