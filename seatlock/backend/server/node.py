"""State shared by all parts of one booking server: identity, clock, roles, liveness."""
from __future__ import annotations

import asyncio
import collections
import os
import time

from common import config

from .booking import BookingService
from .election import RingElection
from .eventlog import EventLog
from .heartbeat import HeartbeatMonitor
from .holds import HoldExpiry
from .lamport import LamportClock
from .mutex import MutexManager
from .peers import PeerClient, PeerUnavailable
from .replication import Replication, Roles
from .storage import SeatStore


class Node:
    def __init__(self, server_id: int) -> None:
        if server_id not in config.SERVERS:
            raise SystemExit(f"Server id {server_id} is not in SEATLOCK_SERVERS {sorted(config.SERVERS)}")
        self.id = server_id
        self.url = config.SERVERS[server_id]
        self.all_ids = sorted(config.SERVERS)
        self.peer_ids = [i for i in self.all_ids if i != server_id]

        self.clock = LamportClock()
        self.events = EventLog(self)
        self.storage = SeatStore(config.DATA_DIR / f"server_{server_id}.db")
        self.http = PeerClient(self)

        self.alive: dict[int, bool] = {p: False for p in self.peer_ids}
        self.coordinator: int | None = None
        self.roles = Roles(primary=self.all_ids[0],
                           backup=self.all_ids[1] if len(self.all_ids) > 1 else None, epoch=0)
        self.settings: dict = dict(config.DEFAULT_SETTINGS)
        self.drop_replies = False
        self.slow_ms = 0
        self.counters: collections.Counter[str] = collections.Counter()
        self.started_at = time.time()
        self.ready = False

        self.mutex = MutexManager(self)
        self.election = RingElection(self)
        self.heartbeat = HeartbeatMonitor(self)
        self.replication = Replication(self)
        self.holds = HoldExpiry(self)
        self.booking = BookingService(self)
        self._tasks: list[asyncio.Task] = []

    # ================================================================== liveness
    def is_alive(self, sid: int | None) -> bool:
        if sid is None:
            return False
        return sid == self.id or self.alive.get(sid, False)

    def live_ids(self) -> list[int]:
        return [i for i in self.all_ids if self.is_alive(i)]

    def alive_peers(self) -> list[int]:
        return [p for p in self.peer_ids if self.alive.get(p)]

    def note_contact(self, sid: int | None) -> None:
        """Any message from `sid` proves it is alive."""
        if sid is None or sid not in self.alive:
            return
        self.heartbeat.misses[sid] = 0
        if not self.alive[sid]:
            self.set_alive(sid, True, "message received")

    def set_alive(self, sid: int, alive: bool, reason: str) -> None:
        if self.alive.get(sid) == alive:
            return
        self.alive[sid] = alive
        if alive:
            self.events.log("PEER_ALIVE", f"S{self.id} sees S{sid} alive ({reason})", peer=sid)
            if self.ready:
                asyncio.create_task(self.on_peer_recovered(sid))
        else:
            self.events.log("CRASH_DETECTED", f"S{self.id} marks S{sid} as crashed ({reason})", peer=sid)
            asyncio.create_task(self.on_peer_dead(sid))

    def receive(self, payload: dict, kind: str = "message") -> int:
        """Lamport update + liveness for every incoming peer message."""
        sender = payload.get("sender")
        if isinstance(sender, int):
            self.note_contact(sender)
        if "ts" in payload:
            seat = str(payload["resource"]).split(":", 1)[-1] if payload.get("resource") else None
            what = f"{kind} {seat}" if seat else kind
            return self.clock.update(payload["ts"], f"received {what} from S{sender}",
                                     peer=sender, kind=kind, seat=seat)
        return self.clock.time

    # ================================================================== reactions
    async def on_peer_dead(self, sid: int) -> None:
        self.mutex.on_peer_dead(sid)
        if self.coordinator == self.id:
            await self.mutex.release_all_of(sid)
        if sid == self.coordinator:
            await self.election.start(f"coordinator S{sid} crashed")
        elif self.coordinator == self.id:
            await self.replication.rebalance_roles()

    async def on_peer_recovered(self, sid: int) -> None:
        if self.coordinator == self.id:
            await self.replication.rebalance_roles()
            try:
                await self.http.post(sid, "/roles", self.roles.as_dict())
            except PeerUnavailable:
                pass

    async def on_became_coordinator(self) -> None:
        if self.settings["mutex_mode"] == "centralized" or self.mutex.central_held:
            await self.mutex.rebuild_lock_table()
        await self.replication.rebalance_roles(force=True)

    def in_startup_grace(self) -> bool:
        """Right after start-up, silent peers may simply not be running yet."""
        return time.time() - self.started_at < config.HEARTBEAT_INTERVAL * (config.HEARTBEAT_MISSES + 1)

    def apply_roles(self, roles: Roles, source: str) -> bool:
        if roles.version() <= self.roles.version():
            return False
        old = self.roles
        self.roles = roles
        self.events.log("ROLES", f"S{self.id} roles epoch {roles.epoch}: primary=S{roles.primary}, "
                                 f"backup=S{roles.backup} (from {source})",
                        primary=roles.primary, backup=roles.backup, epoch=roles.epoch)
        if roles.primary != self.id and (old.primary != roles.primary or roles.backup == self.id):
            # New primary, or we just became the backup: copy the authoritative state.
            asyncio.create_task(self.replication.sync_from_primary(f"roles epoch {roles.epoch}"))
        return True

    def absorb_gossip(self, sid: int, data: dict) -> None:
        """Roles/coordinator piggy-backed on heartbeats."""
        if not isinstance(data, dict):
            return
        if data.get("roles"):
            self.apply_roles(Roles.from_dict(data["roles"]), source=f"heartbeat from S{sid}")
        coord = data.get("coordinator")
        if coord is None or not self.is_alive(coord) or self.election.in_progress:
            return
        if self.coordinator is None:
            self.election.set_coordinator(coord, source=f"learned from S{sid}")
        elif coord != self.coordinator and self.is_alive(self.coordinator):
            # Two live servers believe in different coordinators: settle it with a fresh election.
            asyncio.create_task(self.election.start(
                f"S{sid} says coordinator is S{coord}, I have S{self.coordinator}"))

    async def periodic_checks(self) -> None:
        """Runs after each heartbeat round."""
        coord = self.coordinator
        if coord is None or not self.is_alive(coord):
            if not self.election.in_progress or self.election.stale():
                await self.election.start("watchdog: no live coordinator")
        elif coord == self.id:
            await self.replication.rebalance_roles()
            await self.mutex.sweep_leases()

    # ================================================================== status
    def role_names(self) -> list[str]:
        names = []
        if self.coordinator == self.id:
            names.append("coordinator")
        if self.roles.primary == self.id:
            names.append("primary")
        if self.roles.backup == self.id:
            names.append("backup")
        return names or ["worker"]

    def status(self) -> dict:
        return {
            "id": self.id,
            "url": self.url,
            "pid": os.getpid(),
            "alive": True,
            "ready": self.ready,
            "roles": self.role_names(),
            "role_info": self.roles.as_dict(),
            "coordinator": self.coordinator,
            "clock": self.clock.time,
            "settings": self.settings,
            "drop_replies": self.drop_replies,
            "slow_ms": self.slow_ms,
            "peers_alive": {str(k): v for k, v in self.alive.items()},
            "election_in_progress": self.election.in_progress,
            "counters": dict(self.counters),
            "mutex": self.mutex.stats(),
            "last_seq": self.storage.last_seq(),
            "holds_expired": self.holds.expired_count,
            "backup_unacked": self.replication.backup_unacked,
            "uptime_s": round(time.time() - self.started_at, 1),
        }

    # ================================================================== lifecycle
    async def startup(self) -> None:
        self.events.log("START", f"S{self.id} starting on {self.url}")
        self._tasks.append(asyncio.create_task(self.events.flush_loop()))
        await self.heartbeat.initial_round()

        # Learn the current roles / coordinator from whoever is already running.
        best: Roles | None = None
        coord_votes: collections.Counter[int] = collections.Counter()
        for sid in self.alive_peers():
            try:
                st = await self.http.get(sid, "/status", timeout=2.0)
            except PeerUnavailable:
                continue
            r = Roles.from_dict(st.get("role_info", {}))
            if best is None or r.version() > best.version():
                best = r
            c = st.get("coordinator")
            if c is not None and self.is_alive(c):
                coord_votes[c] += 1
        if best is not None and best.version() > self.roles.version():
            self.apply_roles(best, source="peers at startup")
        if coord_votes:
            self.election.set_coordinator(coord_votes.most_common(1)[0][0], source="peers at startup")

        if self.roles.primary != self.id and self.is_alive(self.roles.primary):
            await self.replication.sync_from_primary("startup")

        self.ready = True
        self._tasks.append(asyncio.create_task(self.heartbeat.run()))
        self._tasks.append(asyncio.create_task(self.holds.run()))
        if self.coordinator is None:
            self._tasks.append(asyncio.create_task(self._startup_election()))
        self.events.log("READY", f"S{self.id} ready: roles={self.role_names()} coordinator=S{self.coordinator}")

    async def _startup_election(self) -> None:
        # Servers launched together are not listening yet during our first heartbeat round.
        # Wait, probe them again, and only then run the election over the complete ring.
        await asyncio.sleep(config.HEARTBEAT_INTERVAL)
        await self.heartbeat.initial_round()
        if self.coordinator is None:
            await self.election.start("startup: no coordinator known")

    async def shutdown(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self.replication.sender_tasks.values():
            t.cancel()
        await self.http.close()
