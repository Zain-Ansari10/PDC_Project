"""Work-pool load balancing (lectures 12 & 14) with retry on another server (lecture 16).

work_pool   -- all requests go into ONE shared queue. Each booking server has a fixed
               number of worker slots; whichever slot is free takes the next request.
               A slow/overloaded server simply takes fewer requests.
round_robin -- the "fixed split" baseline: request i goes to server i mod N regardless
               of how busy it is (requests queue up behind a slow server).

If a server crashes or does not answer in time, the request is retried on a different
server. The request carries the same request_id, so the booking servers recognise a
repeat and never process it twice.
"""
from __future__ import annotations

import asyncio
import collections
import itertools
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx

from common import config

from .hub import Hub


@dataclass
class ServerInfo:
    id: int
    url: str
    alive: bool = False
    status: dict | None = None
    inflight: int = 0
    completed: int = 0
    failed: int = 0
    bucket: int = 0          # completed in the current 1-second window
    latency_total: float = 0.0
    rr_queue: collections.deque = field(default_factory=collections.deque)

    def card(self) -> dict:
        st = self.status or {}
        return {
            "id": self.id,
            "url": self.url,
            "alive": self.alive,
            "roles": st.get("roles", []) if self.alive else [],
            "clock": st.get("clock"),
            "coordinator": st.get("coordinator"),
            "role_info": st.get("role_info"),
            "drop_replies": st.get("drop_replies", False),
            "slow_ms": st.get("slow_ms", 0),
            "last_seq": st.get("last_seq"),
            "election_in_progress": st.get("election_in_progress", False),
            "inflight": self.inflight,
            "completed": self.completed,
            "failed": self.failed,
            "avg_latency_ms": round(1000 * self.latency_total / self.completed, 1) if self.completed else None,
            "queued": len(self.rr_queue),
        }


@dataclass
class Job:
    method: str
    path: str
    body: dict | None
    params: dict | None
    future: asyncio.Future
    request_id: str | None
    created: float = field(default_factory=time.monotonic)
    attempts: int = 0
    excluded: set[int] = field(default_factory=set)
    failed_servers: list[int] = field(default_factory=list)


class NoServerAvailable(Exception):
    pass


class WorkPool:
    def __init__(self, servers: dict[int, ServerInfo], hub: Hub, settings: dict) -> None:
        self.servers = servers
        self.hub = hub
        self.settings = settings      # shared dict, owned by the dispatcher app
        self.shared: collections.deque[Job] = collections.deque()
        self.cond = asyncio.Condition()
        self.client = httpx.AsyncClient(limits=httpx.Limits(max_connections=500, max_keepalive_connections=100))
        self._rr = itertools.count()
        self.retries = 0
        self.history: collections.deque[dict] = collections.deque(maxlen=600)
        self._tasks: list[asyncio.Task] = []

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        for sid in self.servers:
            for slot in range(int(self.settings["slots_per_server"])):
                self._tasks.append(asyncio.create_task(self._worker(sid, slot)))
        self._tasks.append(asyncio.create_task(self._janitor()))
        self._tasks.append(asyncio.create_task(self._load_sampler()))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await self.client.aclose()

    async def notify(self) -> None:
        async with self.cond:
            self.cond.notify_all()

    # ------------------------------------------------------------------ submit
    async def submit(self, method: str, path: str, body: dict | None = None,
                     params: dict | None = None) -> tuple[int, Any, int, Job]:
        loop = asyncio.get_running_loop()
        request_id = (body or {}).get("request_id") if isinstance(body, dict) else None
        job = Job(method, path, body, params, loop.create_future(), request_id)
        await self._enqueue(job, front=False)
        return await job.future

    async def _enqueue(self, job: Job, front: bool) -> None:
        if self.settings["lb_mode"] == "round_robin":
            target = self._pick_round_robin(job)
            if target is None:
                self._fail(job, "no live server available")
                return
            q = self.servers[target].rr_queue
        else:
            q = self.shared
        (q.appendleft if front else q.append)(job)
        await self.notify()

    def _pick_round_robin(self, job: Job) -> int | None:
        ids = sorted(self.servers)
        for _ in range(len(ids)):
            sid = ids[next(self._rr) % len(ids)]
            if self.servers[sid].alive and sid not in job.excluded:
                return sid
        return None

    def _fail(self, job: Job, reason: str) -> None:
        if not job.future.done():
            job.future.set_result((503, {"ok": False, "error": "unavailable", "message": reason,
                                         "request_id": job.request_id}, None, job))

    # ------------------------------------------------------------------ workers
    def _take(self, sid: int) -> Job | None:
        info = self.servers[sid]
        if not info.alive:
            return None
        if info.rr_queue:
            return info.rr_queue.popleft()
        for i, job in enumerate(self.shared):
            if sid not in job.excluded:
                del self.shared[i]
                return job
        return None

    async def _worker(self, sid: int, slot: int) -> None:
        info = self.servers[sid]
        while True:
            async with self.cond:
                job = self._take(sid)
                while job is None:
                    await self.cond.wait()
                    job = self._take(sid)
            await self._execute(info, job)

    async def _execute(self, info: ServerInfo, job: Job) -> None:
        if job.future.done():
            return
        job.attempts += 1
        info.inflight += 1
        t0 = time.monotonic()
        try:
            resp = await self.client.request(job.method, info.url + job.path, json=job.body, params=job.params,
                                             timeout=float(self.settings["attempt_timeout"]))
            if resp.status_code == 503:
                raise httpx.HTTPStatusError("server unavailable", request=resp.request, response=resp)
            try:
                data = resp.json()
            except ValueError:
                data = {"raw": resp.text}
            info.completed += 1
            info.bucket += 1
            info.latency_total += time.monotonic() - t0
            if not job.future.done():
                job.future.set_result((resp.status_code, data, info.id, job))
        except (httpx.TransportError, httpx.HTTPStatusError) as e:
            info.failed += 1
            if isinstance(e, (httpx.ConnectError, httpx.RemoteProtocolError)):
                info.alive = False  # the status poller will bring it back if it answers
            await self._retry(job, info.id, type(e).__name__)
        finally:
            info.inflight -= 1

    async def _retry(self, job: Job, failed: int, reason: str) -> None:
        job.excluded.add(failed)
        job.failed_servers.append(failed)
        self.retries += 1
        eligible = [s for s, i in self.servers.items() if i.alive and s not in job.excluded]
        self.hub.publish("retry", {"type": "retry", "request_id": job.request_id, "path": job.path,
                                   "failed_server": failed, "reason": reason, "attempt": job.attempts,
                                   "will_retry": bool(eligible) and job.attempts < int(self.settings["max_attempts"]),
                                   "message": f"Server S{failed} did not answer ({reason}); "
                                              f"retrying on another server…"})
        if job.attempts >= int(self.settings["max_attempts"]) or not eligible:
            self._fail(job, f"all servers failed (tried {job.failed_servers})")
            return
        await self._enqueue(job, front=True)

    # ------------------------------------------------------------------ housekeeping
    async def _janitor(self) -> None:
        """Fail jobs that waited too long or that no live server may take."""
        while True:
            await asyncio.sleep(1.0)
            now = time.monotonic()
            queues = [self.shared] + [i.rr_queue for i in self.servers.values()]
            for q in queues:
                for job in list(q):
                    eligible = any(i.alive and s not in job.excluded for s, i in self.servers.items())
                    if now - job.created > config.QUEUE_TIMEOUT or not eligible:
                        try:
                            q.remove(job)
                        except ValueError:
                            continue
                        self._fail(job, "timed out in queue" if eligible else "no live server available")
            # round-robin jobs stuck behind a dead server move to a live one
            if self.settings["lb_mode"] == "round_robin":
                for info in self.servers.values():
                    if not info.alive and info.rr_queue:
                        stuck = list(info.rr_queue)
                        info.rr_queue.clear()
                        for job in stuck:
                            await self._enqueue(job, front=True)
            await self.notify()

    async def _load_sampler(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            sample = {
                "t": round(time.time(), 1),
                "servers": {str(s): {"completed": i.bucket, "inflight": i.inflight, "alive": i.alive}
                            for s, i in self.servers.items()},
                "queued": len(self.shared) + sum(len(i.rr_queue) for i in self.servers.values()),
            }
            for i in self.servers.values():
                i.bucket = 0
            self.history.append(sample)
            self.hub.publish("load", {"type": "load", "sample": sample})

    def reset_counters(self) -> None:
        self.retries = 0
        self.history.clear()
        for i in self.servers.values():
            i.completed = i.failed = i.bucket = 0
            i.latency_total = 0.0


def new_request_id() -> str:
    return uuid.uuid4().hex
