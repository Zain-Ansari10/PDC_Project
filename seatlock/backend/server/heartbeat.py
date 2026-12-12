"""Crash detection with heartbeats (lecture 16).

Every HEARTBEAT_INTERVAL (2 s) each server sends a heartbeat to every other server.
A peer that misses HEARTBEAT_MISSES (3) heartbeats in a row is marked dead. Any message
received from a peer (heartbeat or otherwise) proves it is alive again.

Heartbeats also gossip the cluster roles (primary/backup + epoch) and the coordinator,
so a server that missed a /roles message still catches up.
"""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from common import config

from .peers import PeerUnavailable

if TYPE_CHECKING:
    from .node import Node


class HeartbeatMonitor:
    def __init__(self, node: "Node") -> None:
        self.node = node
        self.misses: dict[int, int] = {p: 0 for p in node.peer_ids}
        self.beats_sent = 0

    def payload(self) -> dict:
        return {
            "sender": self.node.id,
            "coordinator": self.node.coordinator,
            "roles": self.node.roles.as_dict(),
            "clock": self.node.clock.time,
        }

    async def beat(self, peer: int) -> bool:
        self.beats_sent += 1
        try:
            # A reply that takes longer than most of the interval counts as a miss, so a
            # round never stretches past HEARTBEAT_INTERVAL (crash detected after ~3 x 2 s).
            resp = await self.node.http.post(peer, "/heartbeat", self.payload(), stamp=False,
                                             timeout=min(config.PEER_TIMEOUT, 0.75 * config.HEARTBEAT_INTERVAL))
        except PeerUnavailable:
            self.misses[peer] += 1
            if self.misses[peer] >= config.HEARTBEAT_MISSES and self.node.alive.get(peer):
                self.node.set_alive(peer, False, f"missed {self.misses[peer]} heartbeats")
            return False
        # note_contact() (called by PeerClient) already reset misses / marked alive
        self.node.absorb_gossip(peer, resp)
        return True

    async def initial_round(self) -> None:
        await asyncio.gather(*(self.beat(p) for p in self.node.peer_ids))

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        next_round = loop.time() + config.HEARTBEAT_INTERVAL
        while True:
            # Fixed-rate rounds: a slow or refused heartbeat does not delay the next round.
            await asyncio.sleep(max(0.0, next_round - loop.time()))
            next_round += config.HEARTBEAT_INTERVAL
            await asyncio.gather(*(self.beat(p) for p in self.node.peer_ids))
            if not self.node.in_startup_grace() or self.node.coordinator is not None:
                asyncio.create_task(self.node.periodic_checks())  # never block the next round
