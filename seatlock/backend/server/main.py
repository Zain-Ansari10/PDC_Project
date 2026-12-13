"""Booking server: one FastAPI app per server, each on its own port.

Run one server:
    python -m server.main --id 1            # port taken from SEATLOCK_SERVERS (default 8001)

Endpoint groups
  customer (called by the dispatcher):  /shows, /shows/{id}/seats, /hold, /pay, /cancel, /book
  peer-to-peer:  /heartbeat, /request, /ok, /release, /mutex/held, /election, /coordinator,
                 /roles, /apply, /replicate, /snapshot, /primary/*
  admin / demo:  /status, /stats, /config, /crash, /drop-replies, /slow, /reset, /events
"""
from __future__ import annotations

import argparse
import asyncio
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from common import config

from .node import Node
from .replication import Roles, ServiceUnavailable


class ReserveIn(BaseModel):
    request_id: str = Field(min_length=1)
    customer_id: str = Field(min_length=1)
    show_id: str
    seats: list[str]


class HoldActionIn(BaseModel):
    request_id: str = Field(min_length=1)
    customer_id: str = Field(min_length=1)
    hold_id: str


def create_app(server_id: int) -> FastAPI:
    node = Node(server_id)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await node.startup()
        yield
        await node.shutdown()

    app = FastAPI(title=f"SeatLock booking server S{server_id}", lifespan=lifespan)
    app.state.node = node

    def stamp(d: dict) -> dict:
        d["ts"] = node.clock.time
        return d

    # ================================================================== customer endpoints
    async def customer_call(coro):
        node.counters["customer_requests"] += 1
        if node.slow_ms:
            await asyncio.sleep(node.slow_ms / 1000.0)  # simulated overload
        try:
            result = await coro
        except ServiceUnavailable as e:
            raise HTTPException(status_code=503, detail=str(e))
        if isinstance(result, dict):
            result["served_by"] = node.id
        if node.drop_replies:
            # The work is done (and recorded under request_id) but the reply never arrives in time.
            node.events.log("DROP_REPLY", f"S{node.id} processed the request but drops the reply",
                            request_id=result.get("request_id") if isinstance(result, dict) else None)
            await asyncio.sleep(config.DROP_REPLY_DELAY)
        return result

    @app.get("/shows")
    async def shows():
        async def run():
            return {"shows": node.storage.list_shows()}
        return await customer_call(run())

    @app.get("/shows/{show_id}/seats")
    async def seats(show_id: str):
        async def run():
            show = node.storage.get_show(show_id)
            if not show:
                raise HTTPException(404, f"unknown show {show_id}")
            return {"show": show, "seats": node.storage.list_seats(show_id),
                    "hold_ttl": node.settings["hold_ttl"]}
        return await customer_call(run())

    @app.get("/holds/{hold_id}")
    async def get_hold(hold_id: str):
        hold = await node.replication.read_hold(hold_id)
        if not hold:
            raise HTTPException(404, "hold not found")
        return {"hold": hold, "served_by": node.id}

    @app.get("/customers/{customer_id}/bookings")
    async def customer_bookings(customer_id: str):
        return {"bookings": node.storage.customer_bookings(customer_id), "served_by": node.id}

    @app.post("/hold")
    async def hold(body: ReserveIn):
        return await customer_call(node.booking.hold(body.request_id, body.customer_id, body.show_id, body.seats))

    @app.post("/book")
    async def book(body: ReserveIn):
        return await customer_call(node.booking.book(body.request_id, body.customer_id, body.show_id, body.seats))

    @app.post("/pay")
    async def pay(body: HoldActionIn):
        return await customer_call(node.booking.pay(body.request_id, body.customer_id, body.hold_id))

    @app.post("/cancel")
    async def cancel(body: HoldActionIn):
        return await customer_call(node.booking.cancel(body.request_id, body.customer_id, body.hold_id))

    # ================================================================== heartbeat
    @app.post("/heartbeat")
    async def heartbeat(payload: dict):
        node.receive(payload, "HEARTBEAT")
        sender = payload.get("sender")
        node.absorb_gossip(sender, payload)
        return {"id": node.id, "coordinator": node.coordinator, "roles": node.roles.as_dict(),
                "clock": node.clock.time}

    # ================================================================== mutual exclusion
    @app.post("/request")
    async def mutex_request(payload: dict):
        node.receive(payload, "REQUEST")
        r, sender, ts = payload["resource"], payload["sender"], payload["ts"]
        if payload.get("kind") == "ra":
            return stamp({"ok": node.mutex.on_ra_request(r, sender, payload.get("req_ts", ts))})
        if node.coordinator != node.id:
            return stamp({"ok": False, "not_coordinator": True, "coordinator": node.coordinator})
        granted = node.mutex.coord_request(r, sender, ts, payload["req_key"])
        if granted:
            node.mutex.messages["centralized"] += 1  # the OK travels back in the reply
        return stamp({"ok": granted})

    @app.post("/ok")
    async def mutex_ok(payload: dict):
        node.receive(payload, "OK")
        r = payload["resource"]
        if payload.get("kind") == "ra":
            node.mutex.on_ra_ok(r, payload["sender"], payload["req_ts"])
            return stamp({"accepted": True})
        return stamp({"accepted": node.mutex.on_central_ok(r, payload["req_key"])})

    @app.post("/release")
    async def mutex_release(payload: dict):
        node.receive(payload, "RELEASE")
        await node.mutex.coord_release(payload["resource"], payload["req_key"])
        return stamp({"ok": True})

    @app.get("/mutex/held")
    async def mutex_held():
        return {"held": node.mutex.held_locks()}

    # ================================================================== election
    @app.post("/election")
    async def election(payload: dict):
        node.receive(payload, "ELECTION")
        asyncio.create_task(node.election.on_election(payload))  # forward without blocking the sender
        return stamp({"ok": True})

    @app.post("/coordinator")
    async def coordinator(payload: dict):
        node.receive(payload, "COORDINATOR")
        asyncio.create_task(node.election.on_coordinator(payload))
        return stamp({"ok": True})

    # ================================================================== replication
    @app.post("/roles")
    async def roles(payload: dict):
        node.receive(payload, "ROLES")
        node.apply_roles(Roles.from_dict(payload), source=f"S{payload.get('sender')}")
        return stamp({"ok": True, "roles": node.roles.as_dict()})

    @app.post("/apply")
    async def apply(payload: dict):
        node.receive(payload, "APPLY")
        if node.roles.primary != node.id:
            return stamp({"status": "not_primary", "roles": node.roles.as_dict()})
        return stamp(await node.replication.apply_as_primary(payload["ops"]))

    @app.post("/replicate")
    async def replicate(payload: dict):
        node.receive(payload, "REPLICATE")
        return stamp(await node.replication.on_replicate(int(payload["seq"]), payload["ops"]))

    @app.get("/snapshot")
    async def snapshot():
        return node.storage.snapshot()

    @app.get("/primary/seats")
    async def primary_seats(show_id: str, seats: str):
        if node.roles.primary != node.id:
            return {"status": "not_primary"}
        return {"seats": node.storage.seat_states(show_id, seats.split(","))}

    @app.get("/primary/holds/{hold_id}")
    async def primary_hold(hold_id: str):
        if node.roles.primary != node.id:
            return {"status": "not_primary"}
        return {"hold": node.storage.get_hold(hold_id)}

    @app.get("/primary/requests/{request_id}")
    async def primary_request(request_id: str):
        if node.roles.primary != node.id:
            return {"status": "not_primary"}
        return {"result": node.storage.get_request(request_id)}

    # ================================================================== admin / demo
    @app.get("/status")
    async def status():
        return node.status()

    @app.get("/stats")
    async def stats():
        return {"server": node.id, "is_primary": node.roles.primary == node.id, **node.storage.stats()}

    @app.get("/bookings")
    async def bookings():
        return {"server": node.id, "bookings": node.storage.all_bookings()}

    @app.get("/lamport")
    async def lamport(limit: int = Query(300, le=4000), q: str | None = None):
        """Recent Lamport clock changes (local tick, send, receive) for the dashboard's clock table."""
        return {"server": node.id, "clock": node.clock.time, "entries": node.clock.recent(limit, q)}

    @app.get("/events")
    async def events(limit: int = Query(200, le=1000)):
        return {"events": list(node.events.recent)[-limit:]}

    @app.post("/config")
    async def set_config(payload: dict):
        unknown = set(payload) - set(config.DEFAULT_SETTINGS)
        if unknown:
            raise HTTPException(400, f"unknown settings: {sorted(unknown)}")
        if "mutex_mode" in payload and payload["mutex_mode"] not in config.MUTEX_MODES:
            raise HTTPException(400, f"mutex_mode must be one of {config.MUTEX_MODES}")
        changed = {k: v for k, v in payload.items() if node.settings.get(k) != v}
        node.settings.update(payload)
        if changed:
            node.events.log("CONFIG", f"S{node.id} settings changed: {changed}", changed=changed)
        if changed.get("mutex_mode") == "centralized" and node.coordinator == node.id:
            node.mutex.c_holder.clear()
            node.mutex.c_queue.clear()
        return {"settings": node.settings}

    @app.post("/crash")
    async def crash():
        node.events.log("CRASH", f"S{node.id} crashing now (failure injection)")

        async def die():
            await asyncio.sleep(0.3)  # let the reply and the last events go out
            os._exit(1)

        asyncio.create_task(die())
        return {"ok": True, "message": f"S{node.id} will exit"}

    @app.post("/drop-replies")
    async def drop_replies(on: bool = True):
        node.drop_replies = on
        node.events.log("FAILURE_INJECTION", f"S{node.id} drop-replies = {on}")
        return {"drop_replies": on}

    @app.post("/slow")
    async def slow(ms: int = 0):
        node.slow_ms = max(0, ms)
        node.events.log("FAILURE_INJECTION", f"S{node.id} artificial overload = {ms} ms per request")
        return {"slow_ms": node.slow_ms}

    @app.post("/reset")
    async def reset():
        """Wipe the seat map cluster-wide (goes through the primary so it replicates)."""
        try:
            res = await node.replication.commit([{"op": "reset"}])
        except ServiceUnavailable as e:
            raise HTTPException(503, str(e))
        node.events.log("RESET", f"S{node.id} reset the seat map")
        return res

    @app.post("/reset-counters")
    async def reset_counters():
        node.counters.clear()
        node.mutex.reset_stats()
        return {"ok": True}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="SeatLock booking server")
    parser.add_argument("--id", type=int, required=True, help="server id (1, 2, 3...)")
    parser.add_argument("--host", default=None, help="bind address (default: host from SEATLOCK_SERVERS)")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--reset-data", action="store_true", help="delete this server's SQLite file first")
    args = parser.parse_args()

    if args.reset_data:
        db = config.DATA_DIR / f"server_{args.id}.db"
        for p in (db, db.with_suffix(".db-wal"), db.with_suffix(".db-shm")):
            p.unlink(missing_ok=True)

    app = create_app(args.id)
    uvicorn.run(app, host=args.host or config.server_host(args.id), port=args.port or config.server_port(args.id),
                log_level=os.getenv("SEATLOCK_UVICORN_LOG", "warning"))


if __name__ == "__main__":
    main()
