"""Mutual exclusion on seats (lecture 10) -- one lock per (show, seat) "resource".

Three modes, switchable at runtime from the admin dashboard:

  none             -- no locking. Two servers can both see a seat as free and both sell
                      it: the race condition / double booking demo (lecture 11).
  centralized      -- the elected coordinator keeps, per seat, the current holder and a
                      queue ordered by (Lamport ts, server id). It replies OK when the seat
                      is free, queues the request otherwise, and sends OK to the next
                      requester on release. ~3 messages per seat (request, OK, release).
  ricart_agrawala  -- broadcast REQUEST(seat, ts, id) to every live server and enter
                      after OK from all of them. A server defers its OK while it holds the
                      seat, or while it wants it with a smaller (ts, id). 2(N-1) messages.

Multi-seat requests lock each seat. With `ordered_locking` the seats are locked in
sorted order, which makes circular waits (deadlock) impossible. With it switched off two
customers locking [A-1, A-2] and [A-2, A-1] can deadlock; the lock timeout detects that.

A local asyncio.Lock per seat first serialises concurrent requests inside one server,
so each server has at most one outstanding distributed request per seat.
"""
from __future__ import annotations

import asyncio
import collections
import heapq
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, AsyncIterator

from common import config

from .peers import PeerUnavailable

if TYPE_CHECKING:
    from .node import Node


class LockTimeout(Exception):
    """Could not acquire every seat lock before the deadline (possible deadlock)."""

    def __init__(self, resource: str, held: list[str]) -> None:
        super().__init__(f"timed out waiting for {resource}")
        self.resource = resource
        self.held = held


@dataclass
class Holder:
    ts: int
    sid: int
    req_key: str
    granted_at: float


def seat_of(resource: str) -> tuple[str, str]:
    show_id, seat = resource.split(":", 1)
    return show_id, seat


class MutexManager:
    def __init__(self, node: "Node") -> None:
        self.node = node
        self.local_locks: dict[str, asyncio.Lock] = collections.defaultdict(asyncio.Lock)

        # --- centralized, requester side
        self.waiting: dict[str, asyncio.Future] = {}        # req_key -> granted future
        self.central_held: dict[str, tuple[str, int]] = {}  # resource -> (req_key, ts)
        # --- centralized, coordinator side
        self.c_holder: dict[str, Holder] = {}
        self.c_queue: dict[str, list[tuple[int, int, str]]] = collections.defaultdict(list)

        # --- Ricart-Agrawala
        self.ra_state: dict[str, str] = {}                  # RELEASED / WANTED / HELD
        self.ra_ts: dict[str, int] = {}
        self.ra_pending: dict[str, set[int]] = {}
        self.ra_event: dict[str, asyncio.Event] = {}
        self.ra_deferred: dict[str, list[tuple[int, int]]] = collections.defaultdict(list)

        # --- statistics: messages sent and critical-section entries per mode
        self.messages: collections.Counter[str] = collections.Counter()
        self.entries: collections.Counter[str] = collections.Counter()
        self.timeouts = 0

    # ================================================================== public API
    @asynccontextmanager
    async def locked(self, show_id: str, seats: list[str]) -> AsyncIterator[None]:
        """Hold the locks for every seat in `seats` for the duration of the block."""
        settings = self.node.settings
        mode = settings["mutex_mode"]
        if mode == "none":
            yield
            return
        resources = [f"{show_id}:{s}" for s in dict.fromkeys(seats)]
        if settings["ordered_locking"]:
            resources.sort()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + float(settings["lock_timeout"])
        acquired: list[str] = []
        try:
            for r in resources:
                await self._acquire(r, mode, deadline, acquired)
                acquired.append(r)
            self.entries[mode] += 1
            yield
        finally:
            for r in reversed(acquired):
                await self._release(r, mode)

    def stats(self) -> dict:
        return {
            "messages": dict(self.messages),
            "entries": dict(self.entries),
            "timeouts": self.timeouts,
            "held": list(self.central_held) + [r for r, s in self.ra_state.items() if s == "HELD"],
            "coordinator_table": {r: h.sid for r, h in self.c_holder.items()},
            "queued": {r: len(q) for r, q in self.c_queue.items() if q},
        }

    def reset_stats(self) -> None:
        self.messages.clear()
        self.entries.clear()
        self.timeouts = 0

    # ================================================================== acquire / release
    async def _acquire(self, r: str, mode: str, deadline: float, acquired: list[str]) -> None:
        loop = asyncio.get_running_loop()
        lock = self.local_locks[r]
        try:
            await asyncio.wait_for(lock.acquire(), max(0.0, deadline - loop.time()))
        except asyncio.TimeoutError:
            self._timed_out(r, acquired)
        try:
            if mode == "centralized":
                await self._central_acquire(r, deadline)
            else:
                await self._ra_acquire(r, deadline)
        except LockTimeout:
            lock.release()
            self._timed_out(r, acquired)
        except BaseException:
            lock.release()
            raise
        _, seat = seat_of(r)
        self.node.events.log("MUTEX_ENTER", f"S{self.node.id} entered critical section for {seat} ({mode})",
                             show_id=seat_of(r)[0], seat=seat, mode=mode)

    def _timed_out(self, r: str, acquired: list[str]) -> None:
        self.timeouts += 1
        show_id, seat = seat_of(r)
        held = [seat_of(x)[1] for x in acquired]
        self.node.events.log(
            "DEADLOCK_SUSPECTED",
            f"S{self.node.id} gave up waiting for {seat} while holding {held or 'nothing'}",
            show_id=show_id, seat=seat, holding=held,
        )
        raise LockTimeout(r, held)

    async def _release(self, r: str, mode: str) -> None:
        try:
            if mode == "centralized":
                await self._central_release(r)
            else:
                await self._ra_release(r)
        finally:
            lock = self.local_locks[r]
            if lock.locked():
                lock.release()
        show_id, seat = seat_of(r)
        self.node.events.log("MUTEX_RELEASE", f"S{self.node.id} released {seat}", show_id=show_id, seat=seat)

    # ================================================================== centralized: requester
    async def _central_acquire(self, r: str, deadline: float) -> None:
        loop = asyncio.get_running_loop()
        show_id, seat = seat_of(r)
        while True:
            if loop.time() > deadline:
                raise LockTimeout(r, [])
            coord = self.node.coordinator
            if coord is None or not self.node.is_alive(coord):
                await asyncio.sleep(0.2)  # election in progress
                continue
            req_key = f"{self.node.id}-{uuid.uuid4().hex[:10]}"
            fut: asyncio.Future = loop.create_future()
            self.waiting[req_key] = fut
            ts = self.node.clock.tick()
            self.node.events.log("MUTEX_REQUEST", f"S{self.node.id} requested {seat} from coordinator S{coord}",
                                 ts=ts, show_id=show_id, seat=seat, mode="centralized", to=coord)
            try:
                if coord == self.node.id:
                    granted = self.coord_request(r, self.node.id, ts, req_key)
                else:
                    self.messages["centralized"] += 1
                    resp = await self.node.http.post(
                        coord, "/request", {"kind": "central", "resource": r, "req_key": req_key, "ts": ts})
                    if resp.get("not_coordinator"):
                        self.waiting.pop(req_key, None)
                        await asyncio.sleep(0.1)
                        continue
                    granted = bool(resp.get("ok"))
            except PeerUnavailable:
                self.waiting.pop(req_key, None)
                await asyncio.sleep(0.3)
                continue
            if granted and not fut.done():
                fut.set_result(True)

            while not fut.done():
                if loop.time() > deadline:
                    self.waiting.pop(req_key, None)
                    await self._central_send_release(r, req_key)  # withdraw from the queue
                    raise LockTimeout(r, [])
                if self.node.coordinator != coord:
                    break  # coordinator changed: ask the new one
                try:
                    await asyncio.wait_for(asyncio.shield(fut), 0.25)
                except asyncio.TimeoutError:
                    pass
            self.waiting.pop(req_key, None)
            if fut.done():
                self.central_held[r] = (req_key, ts)
                return

    async def _central_release(self, r: str) -> None:
        held = self.central_held.pop(r, None)
        if held:
            await self._central_send_release(r, held[0])

    async def _central_send_release(self, r: str, req_key: str) -> None:
        coord = self.node.coordinator
        if coord == self.node.id:
            await self.coord_release(r, req_key)
            return
        if coord is None:
            return
        self.messages["centralized"] += 1
        try:
            await self.node.http.post(coord, "/release", {"resource": r, "req_key": req_key})
        except PeerUnavailable:
            pass  # coordinator crashed; the new one rebuilds its table from live holders

    def on_central_ok(self, r: str, req_key: str) -> bool:
        fut = self.waiting.get(req_key)
        if fut is not None and not fut.done():
            fut.set_result(True)
            return True
        return False  # requester already gave up: coordinator should grant the next one

    # ================================================================== centralized: coordinator
    def coord_request(self, r: str, sid: int, ts: int, req_key: str) -> bool:
        show_id, seat = seat_of(r)
        if r not in self.c_holder:
            self.c_holder[r] = Holder(ts, sid, req_key, time.monotonic())
            self.node.events.log("MUTEX_GRANT", f"Coordinator S{self.node.id} granted {seat} to S{sid}",
                                 show_id=show_id, seat=seat, to=sid, req_ts=ts)
            return True
        heapq.heappush(self.c_queue[r], (ts, sid, req_key))
        self.node.events.log(
            "MUTEX_QUEUE",
            f"Coordinator S{self.node.id} queued S{sid} for {seat} (held by S{self.c_holder[r].sid})",
            show_id=show_id, seat=seat, to=sid, req_ts=ts, queue_len=len(self.c_queue[r]))
        return False

    async def coord_release(self, r: str, req_key: str) -> None:
        h = self.c_holder.get(r)
        if h and h.req_key == req_key:
            del self.c_holder[r]
            await self._grant_next(r)
            return
        q = self.c_queue.get(r)
        if q:
            self.c_queue[r] = [e for e in q if e[2] != req_key]
            heapq.heapify(self.c_queue[r])

    async def _grant_next(self, r: str) -> None:
        q = self.c_queue.get(r)
        show_id, seat = seat_of(r)
        while q:
            ts, sid, key = heapq.heappop(q)
            if sid != self.node.id and not self.node.is_alive(sid):
                continue
            self.c_holder[r] = Holder(ts, sid, key, time.monotonic())
            self.node.events.log("MUTEX_GRANT", f"Coordinator S{self.node.id} granted {seat} to S{sid} (next in queue)",
                                 show_id=show_id, seat=seat, to=sid, req_ts=ts)
            if sid == self.node.id:
                if self.on_central_ok(r, key):
                    return
                del self.c_holder[r]
                continue
            self.messages["centralized"] += 1
            try:
                resp = await self.node.http.post(sid, "/ok", {"kind": "central", "resource": r, "req_key": key})
                if resp.get("accepted"):
                    return
            except PeerUnavailable:
                pass
            if self.c_holder.get(r) and self.c_holder[r].req_key == key:
                del self.c_holder[r]

    async def release_all_of(self, sid: int) -> None:
        """A server crashed: free its locks and drop its queued requests."""
        for r, q in list(self.c_queue.items()):
            self.c_queue[r] = [e for e in q if e[1] != sid]
            heapq.heapify(self.c_queue[r])
        for r, h in list(self.c_holder.items()):
            if h.sid == sid:
                del self.c_holder[r]
                show_id, seat = seat_of(r)
                self.node.events.log("MUTEX_FREED", f"Freed {seat}: holder S{sid} crashed", show_id=show_id, seat=seat)
                await self._grant_next(r)

    async def sweep_leases(self) -> None:
        """Safety net: free locks held longer than the lease (lost release message)."""
        now = time.monotonic()
        for r, h in list(self.c_holder.items()):
            if now - h.granted_at > config.LOCK_LEASE_SECONDS:
                del self.c_holder[r]
                show_id, seat = seat_of(r)
                self.node.events.log("LEASE_EXPIRED", f"Lock on {seat} held by S{h.sid} expired",
                                     show_id=show_id, seat=seat)
                await self._grant_next(r)

    def held_locks(self) -> list[dict]:
        return [{"resource": r, "req_key": k, "ts": ts, "sid": self.node.id} for r, (k, ts) in self.central_held.items()]

    async def rebuild_lock_table(self) -> None:
        """New coordinator: ask every live server which locks it holds (old table died)."""
        self.c_holder.clear()
        self.c_queue.clear()
        entries = list(self.held_locks())
        for sid in self.node.alive_peers():
            try:
                resp = await self.node.http.get(sid, "/mutex/held")
                entries.extend(resp.get("held", []))
            except PeerUnavailable:
                pass
        for e in entries:
            cur = self.c_holder.get(e["resource"])
            if cur is None or (e["ts"], e["sid"]) < (cur.ts, cur.sid):
                self.c_holder[e["resource"]] = Holder(e["ts"], e["sid"], e["req_key"], time.monotonic())
        self.node.events.log("MUTEX_REBUILD",
                             f"Coordinator S{self.node.id} rebuilt lock table ({len(self.c_holder)} held locks)")

    # ================================================================== Ricart-Agrawala
    async def _ra_acquire(self, r: str, deadline: float) -> None:
        loop = asyncio.get_running_loop()
        show_id, seat = seat_of(r)
        ts = self.node.clock.tick()
        self.ra_state[r] = "WANTED"
        self.ra_ts[r] = ts
        targets = self.node.alive_peers()
        pending = set(targets)
        self.ra_pending[r] = pending
        event = self.ra_event[r] = asyncio.Event()
        self.node.events.log("MUTEX_REQUEST", f"S{self.node.id} broadcast REQUEST({seat}, ts={ts}) to {targets}",
                             ts=ts, show_id=show_id, seat=seat, mode="ricart_agrawala", to=targets)

        async def ask(peer: int) -> None:
            for attempt in range(3):
                if self.ra_ts.get(r) != ts or not self.node.is_alive(peer):
                    return
                self.messages["ricart_agrawala"] += 1
                try:
                    resp = await self.node.http.post(peer, "/request",
                                                     {"kind": "ra", "resource": r, "ts": ts, "req_ts": ts})
                except PeerUnavailable:
                    await asyncio.sleep(0.3)
                    continue
                if resp.get("ok"):
                    self.on_ra_ok(r, peer, ts)
                return

        await asyncio.gather(*(ask(p) for p in targets))
        try:
            while True:
                # A crashed server will never answer: stop waiting for it.
                pending.difference_update({p for p in pending if not self.node.is_alive(p)})
                if not pending:
                    break
                if loop.time() > deadline:
                    raise LockTimeout(r, [])
                event.clear()
                try:
                    await asyncio.wait_for(event.wait(), 0.25)
                except asyncio.TimeoutError:
                    pass
        except BaseException:
            await self._ra_release(r)
            raise
        self.ra_state[r] = "HELD"

    def on_ra_request(self, r: str, sender: int, req_ts: int) -> bool:
        """Return True to reply OK now, False to defer the reply until we release."""
        show_id, seat = seat_of(r)
        state = self.ra_state.get(r, "RELEASED")
        mine = (self.ra_ts.get(r, 0), self.node.id)
        if state == "HELD" or (state == "WANTED" and mine < (req_ts, sender)):
            self.ra_deferred[r].append((sender, req_ts))
            self.node.events.log("MUTEX_DEFER",
                                 f"S{self.node.id} deferred S{sender} for {seat} ({state}, mine={mine[0]} < theirs={req_ts})",
                                 show_id=show_id, seat=seat, to=sender, req_ts=req_ts)
            return False
        self.messages["ricart_agrawala"] += 1
        self.node.events.log("MUTEX_OK", f"S{self.node.id} OK to S{sender} for {seat}",
                             show_id=show_id, seat=seat, to=sender, req_ts=req_ts)
        return True

    def on_ra_ok(self, r: str, sender: int, req_ts: int) -> None:
        if self.ra_ts.get(r) != req_ts or self.ra_state.get(r) != "WANTED":
            return  # stale OK for an older request
        pending = self.ra_pending.get(r)
        if pending is not None:
            pending.discard(sender)
            ev = self.ra_event.get(r)
            if ev:
                ev.set()

    async def _ra_release(self, r: str) -> None:
        self.ra_state[r] = "RELEASED"
        self.ra_pending.pop(r, None)
        deferred = self.ra_deferred.pop(r, [])
        show_id, seat = seat_of(r)
        for sender, req_ts in deferred:
            self.messages["ricart_agrawala"] += 1
            self.node.events.log("MUTEX_OK", f"S{self.node.id} sent deferred OK to S{sender} for {seat}",
                                 show_id=show_id, seat=seat, to=sender, req_ts=req_ts)
            asyncio.create_task(self._send_ok(sender, r, req_ts))

    async def _send_ok(self, sid: int, r: str, req_ts: int) -> None:
        try:
            await self.node.http.post(sid, "/ok", {"kind": "ra", "resource": r, "req_ts": req_ts})
        except PeerUnavailable:
            pass

    def on_peer_dead(self, sid: int) -> None:
        """Wake RA waiters so they stop waiting for a crashed server's OK."""
        for ev in self.ra_event.values():
            ev.set()
        for r in list(self.ra_deferred):
            self.ra_deferred[r] = [d for d in self.ra_deferred[r] if d[0] != sid]
