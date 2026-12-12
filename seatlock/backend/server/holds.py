"""Seat hold expiry (lecture 16: the RPC "client crash" -> expiration fix).

A customer who selects seats gets a hold with `expires_at = now + T`. If they close the
app or lose their connection the hold is never paid. The primary runs this background
task every second: any active hold past its deadline is marked expired and its seats go
back to free -- the change is replicated like any other, so every screen updates.

Paying and expiring race on the same hold; both use a compare-and-set on the hold status
inside the primary's single write path, so exactly one of them wins.
"""
from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .node import Node


class HoldExpiry:
    def __init__(self, node: "Node", interval: float = 1.0) -> None:
        self.node = node
        self.interval = interval
        self.expired_count = 0

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            if self.node.roles.primary != self.node.id:
                continue  # only the primary owns the authoritative copy
            try:
                await self.expire_once()
            except Exception as e:  # never let the background task die
                self.node.events.log("EXPIRY_ERROR", f"hold expiry failed: {e!r}")

    async def expire_once(self) -> int:
        now = time.time()
        n = 0
        for hold in self.node.storage.expired_holds(now):
            ts = self.node.clock.tick()
            ops = [{"op": "cas_hold", "hold_id": hold["hold_id"], "expect": "active", "new": "expired"}]
            ops += [{"op": "free_seat_if_hold", "show_id": hold["show_id"], "seat_id": s,
                     "hold_id": hold["hold_id"], "ts": ts, "server_id": self.node.id} for s in hold["seats"]]
            res = await self.node.replication.apply_as_primary(ops)
            if res["status"] == "ok":
                n += 1
                self.expired_count += 1
                self.node.events.log("EXPIRED",
                                     f"Hold {hold['hold_id']} of {hold['customer_id']} expired: "
                                     f"{', '.join(hold['seats'])} released",
                                     show_id=hold["show_id"], seat=",".join(hold["seats"]),
                                     hold_id=hold["hold_id"], customer_id=hold["customer_id"])
        return n
