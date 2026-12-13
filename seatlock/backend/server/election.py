"""Ring election (lecture 10).

The servers form a logical ring ordered by ID (1 -> 2 -> 3 -> 1). Each server knows its
successor's address; dead successors are skipped.

  1. A server that notices the coordinator is gone sends ELECTION([own id]) to its successor.
  2. Each server appends its ID and forwards the message.
  3. When the message comes back to a server already in the list, the election is over:
     the highest ID in the list wins.
  4. A COORDINATOR(winner) message is circulated once around the ring so everyone agrees.

Several servers may start elections at the same time; they all compute the same winner.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import TYPE_CHECKING

from .peers import PeerUnavailable

if TYPE_CHECKING:
    from .node import Node

ELECTION_STALE_AFTER = 6.0  # seconds before a stuck election is restarted


class RingElection:
    def __init__(self, node: "Node") -> None:
        self.node = node
        self.in_progress = False
        self.started_at = 0.0
        self.history: list[dict] = []  # finished elections (for measurements)

    # ------------------------------------------------------------------ ring helpers
    def successors(self) -> list[int]:
        ring = self.node.all_ids
        i = ring.index(self.node.id)
        return ring[i + 1:] + ring[:i]

    def stale(self) -> bool:
        return self.in_progress and time.monotonic() - self.started_at > ELECTION_STALE_AFTER

    async def _send_around(self, path: str, payload: dict) -> int | None:
        """Send to the first live successor. Returns its ID, or None if we are alone."""
        kind = "ELECTION" if path == "/election" else "COORDINATOR"
        # Each hop is a new message: drop the previous hop's sender and Lamport stamp so
        # PeerClient.post stamps it with this server's ID and a fresh tick.
        payload = {k: v for k, v in payload.items() if k not in ("sender", "ts")}
        # Try each successor in ring order, even ones our heartbeat view thinks are down
        # (they may simply not have been probed yet). A successor is skipped only when
        # the message actually fails.
        for sid in self.successors():
            try:
                await self.node.http.post(sid, path, payload)
                return sid
            except PeerUnavailable:
                self.node.events.log("ELECTION_SKIP", f"S{self.node.id} skipped dead successor S{sid}",
                                     election_id=payload.get("election_id"), kind=kind, skipped=sid)
        return None

    # ------------------------------------------------------------------ protocol
    async def start(self, reason: str) -> None:
        if self.in_progress and not self.stale():
            return
        self.in_progress = True
        self.started_at = time.monotonic()
        eid = f"E{self.node.id}-{uuid.uuid4().hex[:6]}"
        ids = [self.node.id]
        nxt = self._next_live()
        self.node.events.log("ELECTION_START", f"S{self.node.id} starts election: {reason}",
                             election_id=eid, ids=ids, to=nxt, reason=reason)
        sent_to = await self._send_around("/election", {"election_id": eid, "initiator": self.node.id, "ids": ids})
        if sent_to is None:
            await self._announce(max(ids), ids, eid)  # alone in the ring

    def _next_live(self) -> int | None:
        for sid in self.successors():
            if self.node.is_alive(sid):
                return sid
        return None

    async def on_election(self, msg: dict) -> None:
        ids: list[int] = list(msg["ids"])
        eid = msg.get("election_id")
        if self.node.id in ids:
            winner = max(ids)
            self.node.events.log("ELECTION_DONE",
                                 f"ELECTION back at S{self.node.id}: ring {ids} -> winner S{winner}",
                                 election_id=eid, ids=ids, winner=winner)
            await self._announce(winner, ids, eid)
            return
        ids.append(self.node.id)
        self.in_progress = True
        self.started_at = time.monotonic()
        nxt = self._next_live()
        self.node.events.log("ELECTION", f"S{self.node.id} adds itself: {ids} -> S{nxt}",
                             election_id=eid, ids=ids, to=nxt)
        sent_to = await self._send_around("/election", {**msg, "ids": ids})
        if sent_to is None:
            await self._announce(max(ids), ids, eid)

    async def _announce(self, winner: int, ids: list[int], eid: str | None) -> None:
        self.set_coordinator(winner, eid, ids)
        await self._send_around("/coordinator", {"election_id": eid, "winner": winner, "ids": ids,
                                                 "seen": [self.node.id]})

    async def on_coordinator(self, msg: dict) -> None:
        seen: list[int] = list(msg.get("seen", []))
        if self.node.id in seen:
            return  # the COORDINATOR message has been all the way round
        self.set_coordinator(msg["winner"], msg.get("election_id"), msg.get("ids"))
        seen.append(self.node.id)
        await self._send_around("/coordinator", {**msg, "seen": seen})

    def set_coordinator(self, winner: int, eid: str | None = None, ids: list[int] | None = None,
                        source: str = "election") -> None:
        prev = self.node.coordinator
        duration = time.monotonic() - self.started_at if self.in_progress else None
        self.in_progress = False
        self.node.coordinator = winner
        if prev != winner:
            self.node.events.log("COORDINATOR", f"S{self.node.id} now knows coordinator = S{winner} ({source})",
                                 election_id=eid, winner=winner, ids=ids, previous=prev,
                                 duration_s=round(duration, 3) if duration is not None else None)
            self.history.append({"winner": winner, "previous": prev, "election_id": eid,
                                 "duration_s": duration, "wall": time.time()})
            if winner == self.node.id:
                asyncio.create_task(self.node.on_became_coordinator())
