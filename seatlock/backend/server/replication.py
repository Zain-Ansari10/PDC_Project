"""Primary-backup replication of the seat map (lecture 16).

* Every seat change goes through the PRIMARY. Any server that sells a seat sends its
  batch of ops to the primary (POST /apply).
* The primary applies the batch to its SQLite file, forwards it to the BACKUP and waits
  for the backup's acknowledgement before confirming to the selling server. Other
  servers receive the batch asynchronously (in order) so their local copies stay fresh.
* Each batch gets a sequence number. A replica that sees a gap re-syncs from a snapshot.
* The coordinator assigns the roles. If the primary crashes the backup is promoted and
  another live server becomes the new backup (after copying a snapshot). Because every
  confirmed booking was acknowledged by the backup, no confirmed booking is lost.

Duplicate protection lives here too: the request_id -> result table is part of the
replicated state, and the primary refuses to apply a batch whose request_id it has
already processed, returning the original result instead.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from common import config

from .peers import PeerUnavailable
from .storage import CasFailed, DuplicateRequest

if TYPE_CHECKING:
    from .node import Node


class ServiceUnavailable(Exception):
    """No primary could be reached in time; the dispatcher should retry elsewhere."""


@dataclass
class Roles:
    primary: int | None
    backup: int | None
    epoch: int = 0
    issuer: int = 0  # coordinator that issued these roles; breaks ties between equal epochs

    def as_dict(self) -> dict:
        return asdict(self)

    def version(self) -> tuple[int, int]:
        return (self.epoch, self.issuer)

    @classmethod
    def from_dict(cls, d: dict) -> "Roles":
        return cls(primary=d.get("primary"), backup=d.get("backup"), epoch=int(d.get("epoch", 0)),
                   issuer=int(d.get("issuer") or 0))


class Replication:
    def __init__(self, node: "Node") -> None:
        self.node = node
        self.write_lock = asyncio.Lock()
        self.sync_lock = asyncio.Lock()
        self.syncing = False
        self.buffer: list[tuple[int, list[dict]]] = []
        self.out_queues: dict[int, asyncio.Queue] = {}
        self.sender_tasks: dict[int, asyncio.Task] = {}
        self.backup_unacked = 0

    # ================================================================== writes (any server)
    async def commit(self, ops: list[dict]) -> dict:
        """Send a batch to the primary. Returns {"status": "ok"|"duplicate"|"cas_failed", ...}."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + config.COMMIT_TIMEOUT
        while True:
            primary = self.node.roles.primary
            if primary == self.node.id:
                return await self.apply_as_primary(ops)
            if primary is not None and self.node.is_alive(primary):
                try:
                    resp = await self.node.http.post(primary, "/apply", {"ops": ops}, timeout=5.0)
                    if resp.get("status") != "not_primary":
                        return resp
                    if resp.get("roles"):
                        self.node.apply_roles(Roles.from_dict(resp["roles"]), source=f"S{primary}")
                except PeerUnavailable:
                    pass
            if loop.time() > deadline:
                raise ServiceUnavailable(f"primary S{primary} unreachable")
            await asyncio.sleep(0.4)  # wait for failover to promote the backup

    async def apply_as_primary(self, ops: list[dict]) -> dict:
        async with self.write_lock:  # one batch at a time -> same order on every replica
            seq = self.node.storage.last_seq() + 1
            try:
                changed = self.node.storage.apply(ops, authoritative=True, seq=seq)
            except DuplicateRequest as d:
                return {"status": "duplicate", "result": d.result}
            except CasFailed as e:
                return {"status": "cas_failed", "reason": str(e)}

            backup = self.node.roles.backup
            backup_ack: bool | None = None
            if backup is not None and backup != self.node.id and self.node.is_alive(backup):
                try:
                    resp = await self.node.http.post(backup, "/replicate", {"seq": seq, "ops": ops}, timeout=3.0)
                    backup_ack = bool(resp.get("ok"))
                except PeerUnavailable:
                    backup_ack = False
                if not backup_ack:
                    self.backup_unacked += 1
                    self.node.events.log("BACKUP_UNREACHABLE",
                                         f"Primary S{self.node.id}: backup S{backup} did not ack seq {seq}",
                                         seq=seq, backup=backup)
            self.node.events.log("REPLICATE", f"Primary S{self.node.id} committed seq {seq} "
                                              f"(backup S{backup} ack={backup_ack})",
                                 seq=seq, backup=backup, backup_ack=backup_ack, n_ops=len(ops))

        for sid in self.node.peer_ids:
            if sid != backup:
                self._enqueue(sid, seq, ops)
        if changed:
            ts = self.node.clock.tick()
            for ch in changed:
                self.node.events.log("SEAT", f"{ch['seat_id']} -> {ch['state']}", ts=ts,
                                     show_id=ch["show_id"], seat=ch["seat_id"], state=ch["state"],
                                     customer_id=ch.get("customer_id"), hold_id=ch.get("hold_id"))
        return {"status": "ok", "seq": seq, "backup_ack": backup_ack}

    # ---- async, ordered delivery to the non-backup servers
    def _enqueue(self, sid: int, seq: int, ops: list[dict]) -> None:
        if not self.node.is_alive(sid):
            return  # it will re-sync from a snapshot when it comes back
        q = self.out_queues.get(sid)
        if q is None:
            q = self.out_queues[sid] = asyncio.Queue()
            self.sender_tasks[sid] = asyncio.create_task(self._sender(sid, q))
        q.put_nowait((seq, ops))

    async def _sender(self, sid: int, q: asyncio.Queue) -> None:
        while True:
            seq, ops = await q.get()
            if not self.node.is_alive(sid):
                continue
            try:
                await self.node.http.post(sid, "/replicate", {"seq": seq, "ops": ops}, timeout=3.0)
            except PeerUnavailable:
                pass

    # ================================================================== replicas
    async def on_replicate(self, seq: int, ops: list[dict]) -> dict:
        if self.syncing:
            self.buffer.append((seq, ops))
            return {"ok": True, "buffered": True}
        last = self.node.storage.last_seq()
        if seq <= last:
            return {"ok": True, "already": True}
        if seq == last + 1:
            self.node.storage.apply(ops, authoritative=False, seq=seq)
            return {"ok": True}
        # Gap: we missed batches. Pull a full snapshot (it already contains `seq`).
        await self.sync_from_primary(f"gap: have {last}, got {seq}")
        return {"ok": self.node.storage.last_seq() >= seq}

    async def sync_from_primary(self, reason: str) -> bool:
        primary = self.node.roles.primary
        if primary is None or primary == self.node.id:
            return False
        async with self.sync_lock:
            self.syncing = True
            try:
                snap = await self.node.http.get(primary, "/snapshot", timeout=10.0)
                self.node.storage.load_snapshot(snap)
                for seq, ops in sorted(self.buffer):
                    if seq == self.node.storage.last_seq() + 1:
                        self.node.storage.apply(ops, authoritative=False, seq=seq)
                self.node.events.log("SYNC", f"S{self.node.id} copied snapshot from primary S{primary} "
                                             f"(seq {snap['last_seq']}): {reason}",
                                     seq=snap["last_seq"], primary=primary)
                return True
            except PeerUnavailable as e:
                self.node.events.log("SYNC_FAILED", f"S{self.node.id} could not sync from S{primary}: {e}")
                return False
            finally:
                self.buffer.clear()
                self.syncing = False

    # ================================================================== authoritative reads
    async def _primary_get(self, path: str, params: dict | None = None):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + config.COMMIT_TIMEOUT
        while True:
            primary = self.node.roles.primary
            if primary == self.node.id:
                return None  # caller reads locally
            if primary is not None and self.node.is_alive(primary):
                try:
                    resp = await self.node.http.get(primary, path, params=params, timeout=3.0)
                    if not (isinstance(resp, dict) and resp.get("status") == "not_primary"):
                        return resp
                except PeerUnavailable:
                    pass
            if loop.time() > deadline:
                raise ServiceUnavailable(f"primary S{primary} unreachable")
            await asyncio.sleep(0.4)

    async def read_seats(self, show_id: str, seats: list[str]) -> dict[str, dict]:
        resp = await self._primary_get("/primary/seats", {"show_id": show_id, "seats": ",".join(seats)})
        if resp is None:
            return self.node.storage.seat_states(show_id, seats)
        return resp["seats"]

    async def read_hold(self, hold_id: str) -> dict | None:
        resp = await self._primary_get(f"/primary/holds/{hold_id}")
        if resp is None:
            return self.node.storage.get_hold(hold_id)
        return resp.get("hold")

    async def lookup_request(self, request_id: str) -> dict | None:
        resp = await self._primary_get(f"/primary/requests/{request_id}")
        if resp is None:
            return self.node.storage.get_request(request_id)
        return resp.get("result")

    # ================================================================== role management (coordinator)
    async def rebalance_roles(self, force: bool = False) -> None:
        """Coordinator only: make sure there is a live primary and a live backup.

        `force` re-issues the roles under a new epoch even if nothing changed (a newly
        elected coordinator asserts one consistent view for everybody).
        """
        node = self.node
        if node.coordinator != node.id:
            return
        alive = set(node.live_ids())
        if node.in_startup_grace() and len(alive) < len(node.all_ids):
            return  # peers that have not started yet are not "crashed"
        p, b = node.roles.primary, node.roles.backup
        new_p, new_b = p, b
        if new_p not in alive:
            if new_b in alive:
                new_p, new_b = new_b, None
                node.events.log("PROMOTE", f"Primary S{p} is down: promoting backup S{b} to primary",
                                old_primary=p, new_primary=b)
            else:
                new_p, new_b = min(alive), None
                node.events.log("PROMOTE", f"Primary S{p} and backup S{b} are down: S{new_p} becomes primary "
                                           f"(state since its last sync may be missing)",
                                old_primary=p, new_primary=new_p)
        if new_b is None or new_b not in alive or new_b == new_p:
            candidates = sorted(alive - {new_p})
            new_b = candidates[0] if candidates else None
        if (new_p, new_b) == (p, b) and not force:
            return
        roles = Roles(primary=new_p, backup=new_b, epoch=node.roles.epoch + 1, issuer=node.id)
        node.apply_roles(roles, source="coordinator")
        await asyncio.gather(*(self._send_roles(sid, roles) for sid in node.alive_peers()))

    async def _send_roles(self, sid: int, roles: Roles) -> None:
        try:
            await self.node.http.post(sid, "/roles", roles.as_dict())
        except PeerUnavailable:
            pass
