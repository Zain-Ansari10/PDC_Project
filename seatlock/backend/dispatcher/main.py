"""Dispatcher (port 8000): the only address the frontend and simulator talk to.

Run:
    python -m dispatcher.main

Public API (customer app)
    GET  /api/shows
    GET  /api/shows/{show_id}/seats
    GET  /api/holds/{hold_id}
    GET  /api/customers/{customer_id}/bookings
    POST /api/hold     {request_id?, customer_id, show_id, seats[]}
    POST /api/pay      {request_id?, customer_id, hold_id}
    POST /api/cancel   {request_id?, customer_id, hold_id}
    POST /api/book     {request_id?, customer_id, show_id, seats[]}   (hold + pay in one step)

Admin API (dashboard) -- see README for the full list; WebSocket feed at /ws.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import os
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
import uvicorn
from fastapi import Body, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from common import config

from .hub import ALL_TOPICS, Hub
from .procs import start_server
from .workpool import ServerInfo, WorkPool, new_request_id

SERVER_SETTING_KEYS = set(config.DEFAULT_SETTINGS)
DISPATCHER_SETTING_KEYS = {"lb_mode", "attempt_timeout", "max_attempts"}
ELECTION_EVENTS = {"ELECTION_START", "ELECTION", "ELECTION_SKIP", "ELECTION_DONE", "COORDINATOR",
                   "CRASH_DETECTED", "PROMOTE", "ROLES"}


class Dispatcher:
    def __init__(self) -> None:
        self.hub = Hub()
        self.servers = {sid: ServerInfo(sid, url) for sid, url in config.SERVERS.items()}
        self.settings: dict[str, Any] = {
            **config.DEFAULT_SETTINGS,
            "lb_mode": "work_pool",
            "slots_per_server": config.SLOTS_PER_SERVER,
            "attempt_timeout": config.ATTEMPT_TIMEOUT,
            "max_attempts": config.MAX_ATTEMPTS,
        }
        self.pool = WorkPool(self.servers, self.hub, self.settings)
        self.admin = httpx.AsyncClient(timeout=3.0)
        self.events: collections.deque[dict] = collections.deque(maxlen=2000)
        self.results: list[dict] = []        # finished rushes
        self.measurements: list[dict] = []   # crash -> new coordinator / primary timings
        self.pending_crashes: list[dict] = []
        self.rush_task: asyncio.Task | None = None
        self.failovers: list[dict] = []      # finished failover simulations
        self.failover_task: asyncio.Task | None = None
        self._tasks: list[asyncio.Task] = []

    # ================================================================== lifecycle
    async def start(self) -> None:
        self._tasks.append(asyncio.create_task(self.hub.run()))
        self._tasks.append(asyncio.create_task(self._poll_status()))
        self.pool.start()

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await self.pool.stop()
        await self.admin.aclose()

    # ================================================================== cluster view
    def view(self) -> dict:
        cards = [s.card() for s in sorted(self.servers.values(), key=lambda s: s.id)]
        alive = [s for s in self.servers.values() if s.alive and s.status]
        coord = primary = backup = None
        if alive:
            best = max(alive, key=lambda s: ((s.status.get("role_info") or {}).get("epoch", 0),
                                             (s.status.get("role_info") or {}).get("issuer", 0)))
            info = best.status.get("role_info") or {}
            primary, backup = info.get("primary"), info.get("backup")
            votes = collections.Counter(s.status.get("coordinator") for s in alive if s.status.get("coordinator"))
            coord = votes.most_common(1)[0][0] if votes else None
        return {"servers": cards, "coordinator": coord, "primary": primary, "backup": backup}

    async def _poll_status(self) -> None:
        while True:
            await asyncio.gather(*(self._poll_one(s) for s in self.servers.values()))
            view = self.view()
            self.hub.publish("servers", {"type": "servers", **view})
            self._check_failover(view)
            await asyncio.sleep(1.0)

    async def _poll_one(self, info: ServerInfo) -> None:
        try:
            r = await self.admin.get(f"{info.url}/status", timeout=1.0)
            status = r.json()
            ok = True
        except (httpx.HTTPError, ValueError):
            status, ok = None, False
        was_alive = info.alive
        info.alive = ok
        if ok:
            info.status = status
            if not was_alive:
                await self._push_settings(info.id)  # restarted servers start with defaults
                await self.pool.notify()

    async def _push_settings(self, sid: int) -> None:
        payload = {k: self.settings[k] for k in SERVER_SETTING_KEYS}
        try:
            await self.admin.post(f"{self.servers[sid].url}/config", json=payload)
        except httpx.HTTPError:
            pass

    def _check_failover(self, view: dict) -> None:
        """After an injected crash, time how long until the cluster agrees on new roles."""
        for crash in list(self.pending_crashes):
            alive = [s for s in self.servers.values() if s.alive and s.status and s.id != crash["server"]]
            if not alive:
                continue
            coords = {s.status.get("coordinator") for s in alive}
            elected = (not crash["was_coordinator"]) or (len(coords) == 1 and crash["server"] not in coords
                                                         and None not in coords)
            promoted = (not crash["was_primary"]) or (view["primary"] not in (None, crash["server"]))
            if elected and promoted:
                m = {**crash, "recovered_after_s": round(time.time() - crash["t_crash"], 2),
                     "new_coordinator": view["coordinator"], "new_primary": view["primary"]}
                m["detect_s"] = self._detection_delay(crash)
                self.pending_crashes.remove(crash)
                self.measurements.append(m)
                self.hub.publish("measurement", {"type": "measurement", **m})

    def _detection_delay(self, crash: dict) -> float | None:
        for e in self.events:
            if e.get("event") == "CRASH_DETECTED" and e.get("peer") == crash["server"] and e["wall"] >= crash["t_crash"]:
                return round(e["wall"] - crash["t_crash"], 2)
        return None

    def busy(self) -> str | None:
        if self.rush_task and not self.rush_task.done():
            return "a rush is running"
        if self.failover_task and not self.failover_task.done():
            return "a failover simulation is running"
        return None

    def primary_id(self) -> int | None:
        return self.view()["primary"]

    # ================================================================== events from servers
    def ingest_events(self, events: list[dict]) -> None:
        seat_updates, log_events, election = [], [], []
        for e in events:
            if e.get("event") == "SEAT":
                seat_updates.append({"show_id": e.get("show_id"), "seat_id": e.get("seat"), "state": e.get("state"),
                                     "customer_id": e.get("customer_id"), "hold_id": e.get("hold_id"),
                                     "ts": e.get("ts"), "server": e.get("server")})
                continue
            self.events.append(e)
            log_events.append(e)
            if e.get("event") in ELECTION_EVENTS:
                election.append(e)
        if seat_updates:
            self.hub.publish("seats", {"type": "seats", "updates": seat_updates})
        if log_events:
            self.hub.publish("events", {"type": "events", "events": log_events})
        if election:
            self.hub.publish("election", {"type": "election", "events": election})

    # ================================================================== admin helpers
    async def server_call(self, sid: int, method: str, path: str, **kw) -> Any:
        if sid not in self.servers:
            raise HTTPException(404, f"unknown server {sid}")
        try:
            r = await self.admin.request(method, f"{self.servers[sid].url}{path}", **kw)
        except httpx.HTTPError as e:
            raise HTTPException(502, f"S{sid} unreachable: {type(e).__name__}")
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        return r.json()

    async def primary_call(self, method: str, path: str, **kw) -> Any:
        pid = self.primary_id()
        if pid is None:
            raise HTTPException(503, "no live primary")
        return await self.server_call(pid, method, path, **kw)

    async def broadcast_settings(self) -> None:
        payload = {k: self.settings[k] for k in SERVER_SETTING_KEYS}
        await asyncio.gather(*(self.admin.post(f"{s.url}/config", json=payload)
                               for s in self.servers.values() if s.alive), return_exceptions=True)
        self.hub.publish("settings", {"type": "settings", "settings": self.settings})

    async def stats(self) -> dict:
        try:
            seat_stats = await self.primary_call("GET", "/stats")
        except HTTPException as e:
            seat_stats = {"error": e.detail}
        await asyncio.gather(*(self._poll_one(s) for s in self.servers.values()))  # fresh counters
        msgs: collections.Counter[str] = collections.Counter()
        entries: collections.Counter[str] = collections.Counter()
        duplicates = timeouts = 0
        for s in self.servers.values():
            st = s.status if s.alive else None
            if not st:
                continue
            msgs.update(st["mutex"]["messages"])
            entries.update(st["mutex"]["entries"])
            duplicates += st["counters"].get("duplicates", 0)
            timeouts += st["mutex"]["timeouts"]
        per_mode = {m: {"messages": msgs[m], "entries": entries[m],
                        "per_booking": round(msgs[m] / entries[m], 2) if entries[m] else None}
                    for m in ("centralized", "distributed")}
        return {
            "seats": seat_stats,
            "double_booked_seats": seat_stats.get("double_booked_seats"),
            "extra_bookings": seat_stats.get("extra_bookings"),
            "duplicate_charges": seat_stats.get("duplicate_charges"),
            "messages": per_mode,
            "duplicates_recognised": duplicates,
            "lock_timeouts": timeouts,
            "dispatcher_retries": self.pool.retries,
            "requests_per_server": {s.id: s.completed for s in self.servers.values()},
            "settings": self.settings,
        }


D = Dispatcher()
LISTEN_PORT = config.DISPATCHER_PORT  # updated by main() if --port is given


@asynccontextmanager
async def lifespan(app: FastAPI):
    await D.start()
    yield
    await D.stop()


app = FastAPI(title="SeatLock dispatcher", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ====================================================================== customer API
async def forward(method: str, path: str, body: dict | None = None, params: dict | None = None) -> JSONResponse:
    status, data, served_by, job = await D.pool.submit(method, path, body, params)
    if isinstance(data, dict):
        data["_meta"] = {"served_by": served_by, "attempts": job.attempts, "retried": job.attempts > 1,
                         "failed_servers": job.failed_servers}
    headers = {"X-Served-By": str(served_by)} if served_by else {}
    return JSONResponse(data, status_code=status, headers=headers)


async def _json_body(request: Request, required: tuple[str, ...]) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "body must be JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "body must be a JSON object")
    missing = [k for k in required if not body.get(k)]
    if missing:
        raise HTTPException(422, f"missing fields: {missing}")
    body.setdefault("request_id", new_request_id())  # clients SHOULD send their own for safe retries
    return body


@app.get("/api/health")
async def health():
    return {"ok": True, "servers_alive": [s.id for s in D.servers.values() if s.alive]}


@app.get("/api/shows")
async def shows():
    return await forward("GET", "/shows")


@app.get("/api/shows/{show_id}/seats")
async def show_seats(show_id: str):
    return await forward("GET", f"/shows/{show_id}/seats")


@app.get("/api/holds/{hold_id}")
async def get_hold(hold_id: str):
    return await forward("GET", f"/holds/{hold_id}")


@app.get("/api/customers/{customer_id}/bookings")
async def customer_bookings(customer_id: str):
    return await forward("GET", f"/customers/{customer_id}/bookings")


@app.post("/api/hold")
async def hold(request: Request):
    return await forward("POST", "/hold", await _json_body(request, ("customer_id", "show_id", "seats")))


@app.post("/api/book")
async def book(request: Request):
    return await forward("POST", "/book", await _json_body(request, ("customer_id", "show_id", "seats")))


@app.post("/api/pay")
async def pay(request: Request):
    return await forward("POST", "/pay", await _json_body(request, ("customer_id", "hold_id")))


@app.post("/api/cancel")
async def cancel(request: Request):
    return await forward("POST", "/cancel", await _json_body(request, ("customer_id", "hold_id")))


# ====================================================================== internal (servers -> dispatcher)
@app.post("/internal/events")
async def internal_events(payload: dict):
    D.ingest_events(payload.get("events", []))
    return {"ok": True}


# ====================================================================== admin API
@app.get("/api/admin/servers")
async def admin_servers():
    return D.view()


@app.get("/api/admin/settings")
async def admin_get_settings():
    return {"settings": D.settings}


@app.post("/api/admin/settings")
async def admin_set_settings(payload: dict):
    allowed = SERVER_SETTING_KEYS | DISPATCHER_SETTING_KEYS
    unknown = set(payload) - allowed
    if unknown:
        raise HTTPException(400, f"unknown settings {sorted(unknown)}; allowed: {sorted(allowed)}")
    if "mutex_mode" in payload and payload["mutex_mode"] not in config.MUTEX_MODES:
        raise HTTPException(400, f"mutex_mode must be one of {config.MUTEX_MODES}")
    if "lb_mode" in payload and payload["lb_mode"] not in ("work_pool", "round_robin"):
        raise HTTPException(400, "lb_mode must be work_pool or round_robin")
    D.settings.update(payload)
    await D.broadcast_settings()
    return {"settings": D.settings}


@app.post("/api/admin/servers/{sid}/crash")
async def admin_crash(sid: int):
    view = D.view()
    crash = {"server": sid, "t_crash": time.time(), "was_coordinator": view["coordinator"] == sid,
             "was_primary": view["primary"] == sid}
    result = await D.server_call(sid, "POST", "/crash")
    D.pending_crashes.append(crash)
    return {**result, "crash": crash}


@app.post("/api/admin/servers/{sid}/restart")
async def admin_restart(sid: int):
    if sid not in D.servers:
        raise HTTPException(404, f"unknown server {sid}")
    if D.servers[sid].alive:
        raise HTTPException(409, f"S{sid} is already running")
    pid = start_server(sid)
    return {"ok": True, "pid": pid, "message": f"S{sid} starting (pid {pid})"}


@app.post("/api/admin/servers/{sid}/drop-replies")
async def admin_drop_replies(sid: int, on: bool = True):
    return await D.server_call(sid, "POST", "/drop-replies", params={"on": str(on).lower()})


@app.post("/api/admin/servers/{sid}/slow")
async def admin_slow(sid: int, ms: int = 0):
    return await D.server_call(sid, "POST", "/slow", params={"ms": ms})


@app.get("/api/admin/stats")
async def admin_stats():
    return await D.stats()


@app.get("/api/admin/bookings")
async def admin_bookings():
    return await D.primary_call("GET", "/bookings")


@app.get("/api/admin/events")
async def admin_events(limit: int = Query(300, le=2000), sort: str = "lamport"):
    events = list(D.events)[-limit:]
    if sort == "lamport":
        events.sort(key=lambda e: (e.get("ts", 0), e.get("server", 0)))
    return {"events": events}


@app.get("/api/admin/lamport")
async def admin_lamport(limit: int = Query(300, ge=10, le=2000), q: str | None = None):
    """Every server's recent Lamport clock changes merged into one (timestamp, server ID) order."""
    async def fetch(s: ServerInfo) -> dict | None:
        try:
            r = await D.admin.get(f"{s.url}/lamport", params={"limit": limit, **({"q": q} if q else {})}, timeout=2.0)
            return r.json()
        except (httpx.HTTPError, ValueError):
            return None

    replies = [r for r in await asyncio.gather(*(fetch(s) for s in D.servers.values() if s.alive)) if r]
    # A busy server's window covers less Lamport time than a quiet one's. Start the merged table where
    # every full window has data, so no column looks empty just because its older rows were cut off.
    cutoff = max((r["entries"][0]["after"] for r in replies if len(r["entries"]) >= limit), default=0)
    entries = [{**e, "server": r["server"]} for r in replies for e in r["entries"] if e["after"] >= cutoff]
    entries.sort(key=lambda e: (e["after"], e["server"], e["seq"]))
    return {"entries": entries[-limit:], "clocks": {r["server"]: r["clock"] for r in replies}}


@app.get("/api/admin/load")
async def admin_load():
    return {"history": list(D.pool.history)}


@app.get("/api/admin/results")
async def admin_results():
    return {"rushes": D.results, "measurements": D.measurements, "failovers": D.failovers}


@app.post("/api/admin/reset")
async def admin_reset(clear_results: bool = False):
    res = await D.primary_call("POST", "/reset", timeout=15.0)
    await asyncio.gather(*(D.admin.post(f"{s.url}/reset-counters") for s in D.servers.values() if s.alive),
                         return_exceptions=True)
    D.pool.reset_counters()
    if clear_results:
        D.results.clear()
        D.measurements.clear()
        D.failovers.clear()
    D.hub.publish("seats", {"type": "seats", "updates": [{"show_id": "*", "seat_id": "*", "state": "reset"}]})
    return {"ok": True, "primary": res}


@app.post("/api/admin/rush")
async def admin_rush(payload: dict | None = Body(default=None)):
    """Start the rush simulator in the background (e.g. "Start 200-user rush")."""
    from simulator.rush import RushConfig, run_rush  # local import: simulator is optional

    if D.busy():
        raise HTTPException(409, f"{D.busy()}: wait for it to finish")
    cfg = RushConfig(**{k: v for k, v in (payload or {}).items() if k in RushConfig.__dataclass_fields__})
    cfg.base_url = f"http://127.0.0.1:{LISTEN_PORT}"

    async def go():
        D.hub.publish("rush", {"type": "rush", "status": "running", "config": cfg.__dict__})
        try:
            summary = await run_rush(cfg)
        except Exception as e:  # surface failures on the dashboard
            D.hub.publish("rush", {"type": "rush", "status": "error", "error": repr(e)})
            return
        D.results.append(summary)
        D.hub.publish("rush", {"type": "rush", "status": "done", "summary": summary})

    D.rush_task = asyncio.create_task(go())
    return {"ok": True, "config": cfg.__dict__}


@app.post("/api/admin/failover")
async def admin_failover(payload: dict | None = Body(default=None)):
    """Run the failover simulation in the background: steady traffic, a scheduled crash, a restart."""
    from simulator.failover import FailoverConfig, run_failover

    if D.busy():
        raise HTTPException(409, f"{D.busy()}: wait for it to finish")
    fields = FailoverConfig.__dataclass_fields__
    cfg = FailoverConfig(**{k: v for k, v in (payload or {}).items() if k in fields and k != "base_url"})
    cfg.target = str(cfg.target)
    cfg.base_url = f"http://127.0.0.1:{LISTEN_PORT}"
    try:
        cfg.validate()
    except ValueError as e:
        raise HTTPException(422, str(e))
    if any(not s.alive for s in D.servers.values()):
        raise HTTPException(409, "start every server first (a crashed server is still down)")

    def emit(e: dict) -> None:
        D.hub.publish("failover", {"type": "failover", **e})

    async def go():
        try:
            summary = await run_failover(cfg, emit)
        except Exception as e:  # surface failures on the dashboard
            emit({"status": "error", "error": str(e) or repr(e)})
            return
        D.failovers.append(summary)
        emit({"status": "done", "summary": summary})

    D.failover_task = asyncio.create_task(go())
    return {"ok": True}


# ====================================================================== WebSocket
@app.websocket("/ws")
async def ws(websocket: WebSocket, topics: str | None = None):
    await websocket.accept()
    wanted = {t.strip() for t in topics.split(",")} & ALL_TOPICS if topics else set(ALL_TOPICS)
    D.hub.subscribe(websocket, wanted)
    await websocket.send_json({
        "type": "hello",
        "topics": sorted(wanted),
        "settings": D.settings,
        **D.view(),
        "events": sorted(list(D.events)[-200:], key=lambda e: (e.get("ts", 0), e.get("server", 0))),
        "load": list(D.pool.history)[-60:],
        "results": {"rushes": D.results[-20:], "measurements": D.measurements[-20:],
                    "failovers": D.failovers[-10:]},
    })
    try:
        while True:
            await websocket.receive_text()  # clients may send pings; we ignore them
    except WebSocketDisconnect:
        pass
    finally:
        D.hub.unsubscribe(websocket)


def main() -> None:
    parser = argparse.ArgumentParser(description="SeatLock dispatcher")
    parser.add_argument("--host", default=config.DISPATCHER_HOST)
    parser.add_argument("--port", type=int, default=config.DISPATCHER_PORT)
    args = parser.parse_args()
    global LISTEN_PORT
    LISTEN_PORT = args.port
    uvicorn.run(app, host=args.host, port=args.port, log_level=os.getenv("SEATLOCK_UVICORN_LOG", "warning"))


if __name__ == "__main__":
    main()
