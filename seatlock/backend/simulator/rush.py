"""Rush simulator: hundreds of customers try to book at the same moment.

Usage (cluster must be running):
    python -m simulator.rush --users 200 --hot-seats 10
    python -m simulator.rush --users 200 --flow hold_pay
    python -m simulator.rush --users 50 --deadlock          # half the users lock seats in reverse order
    python -m simulator.rush --users 300 --spread           # everyone wants a different seat (load test)

Each customer sends one booking for random seats out of a small "hot" set, so many
customers fight over the same seats. The summary shows how many succeeded, which server
served them, latency, and -- most importantly -- how many seats were double-booked.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import random
import statistics
import time
import uuid
from dataclasses import asdict, dataclass

import httpx

from common import config
from server.storage import all_seat_ids


@dataclass
class RushConfig:
    users: int = 200
    show_id: str = "show-1"
    hot_seats: int = 10          # size of the contested seat pool
    seats_per_user: int = 1
    flow: str = "book"           # "book" (one step) or "hold_pay" (hold, then pay)
    spread: bool = False         # every user picks a different seat (no contention)
    deadlock: bool = False       # two seats; half the users ask for them in reverse order
    ramp_seconds: float = 0.0    # spread the start times over this many seconds
    timeout: float = 60.0
    base_url: str = config.DISPATCHER_URL
    seed: int | None = None


def _pick_seats(cfg: RushConfig, i: int, rng: random.Random, seats: list[str]) -> list[str]:
    if cfg.deadlock:
        pair = seats[:2]
        return pair if i % 2 == 0 else list(reversed(pair))
    if cfg.spread:
        start = (i * cfg.seats_per_user) % len(seats)
        return [seats[(start + k) % len(seats)] for k in range(cfg.seats_per_user)]
    pool = seats[:max(cfg.hot_seats, cfg.seats_per_user)]
    return rng.sample(pool, cfg.seats_per_user)


async def _customer(client: httpx.AsyncClient, cfg: RushConfig, i: int, seats: list[str], delay: float) -> dict:
    if delay:
        await asyncio.sleep(delay)
    customer = f"sim-{i:04d}"
    t0 = time.perf_counter()
    out: dict = {"customer": customer, "seats": seats}
    try:
        if cfg.flow == "hold_pay":
            r = await client.post("/api/hold", json={"request_id": uuid.uuid4().hex, "customer_id": customer,
                                                     "show_id": cfg.show_id, "seats": seats})
            data = r.json()
            if r.status_code == 200 and data.get("ok"):
                r = await client.post("/api/pay", json={"request_id": uuid.uuid4().hex, "customer_id": customer,
                                                        "hold_id": data["hold_id"]})
                data = r.json()
        else:
            r = await client.post("/api/book", json={"request_id": uuid.uuid4().hex, "customer_id": customer,
                                                     "show_id": cfg.show_id, "seats": seats})
            data = r.json()
        out.update(status=r.status_code, ok=bool(data.get("ok")), error=data.get("error"),
                   served_by=(data.get("_meta") or {}).get("served_by"),
                   attempts=(data.get("_meta") or {}).get("attempts", 1),
                   booking_ids=data.get("booking_ids") or [])
    except (httpx.HTTPError, ValueError) as e:
        out.update(status=None, ok=False, error=type(e).__name__, served_by=None, attempts=0, booking_ids=[])
    out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return out


async def run_rush(cfg: RushConfig) -> dict:
    rng = random.Random(cfg.seed)
    seats = all_seat_ids()
    async with httpx.AsyncClient(base_url=cfg.base_url, timeout=cfg.timeout,
                                 limits=httpx.Limits(max_connections=max(cfg.users, 10))) as client:
        before = (await client.get("/api/admin/stats")).json()
        settings = (await client.get("/api/admin/settings")).json()["settings"]
        t0 = time.perf_counter()
        tasks = []
        for i in range(cfg.users):
            delay = rng.uniform(0, cfg.ramp_seconds) if cfg.ramp_seconds else 0.0
            tasks.append(_customer(client, cfg, i, _pick_seats(cfg, i, rng, seats), delay))
        results = await asyncio.gather(*tasks)
        duration = time.perf_counter() - t0
        await asyncio.sleep(0.5)  # let replication settle before reading stats
        after = (await client.get("/api/admin/stats")).json()

    lat = [r["latency_ms"] for r in results if r["ok"]]
    errors = collections.Counter(r["error"] for r in results if not r["ok"])
    served = collections.Counter(str(r["served_by"]) for r in results if r["served_by"] is not None)

    def delta(key: str) -> int | None:
        a, b = after.get(key), before.get(key)
        return (a - b) if isinstance(a, int) and isinstance(b, int) else a

    summary = {
        "when": time.strftime("%Y-%m-%d %H:%M:%S"),
        "config": {k: v for k, v in asdict(cfg).items() if k != "base_url"},
        "mutex_mode": settings.get("mutex_mode"),
        "ordered_locking": settings.get("ordered_locking"),
        "lb_mode": settings.get("lb_mode"),
        "users": cfg.users,
        "succeeded": sum(1 for r in results if r["ok"]),
        "failed": sum(1 for r in results if not r["ok"]),
        "errors": dict(errors),
        "served_by": dict(sorted(served.items())),
        "retried": sum(1 for r in results if (r.get("attempts") or 1) > 1),
        "duration_s": round(duration, 2),
        "throughput_rps": round(cfg.users / duration, 1) if duration else None,
        "latency_ms": {
            "p50": round(statistics.median(lat), 1) if lat else None,
            "p95": round(statistics.quantiles(lat, n=20)[18], 1) if len(lat) >= 20 else None,
            "max": max(lat) if lat else None,
        },
        "double_booked_seats": after.get("double_booked_seats"),
        "new_double_bookings": delta("extra_bookings"),
        "messages": after.get("messages"),
        "confirmed_booking_ids": [b for r in results if r["ok"] for b in r["booking_ids"]],
    }
    return summary


def _print(summary: dict) -> None:
    s = dict(summary)
    s["confirmed_booking_ids"] = f"<{len(s['confirmed_booking_ids'])} ids>"
    print(json.dumps(s, indent=2))


def main() -> None:
    p = argparse.ArgumentParser(description="SeatLock rush simulator")
    p.add_argument("--users", type=int, default=200)
    p.add_argument("--show", default="show-1")
    p.add_argument("--hot-seats", type=int, default=10)
    p.add_argument("--seats-per-user", type=int, default=1)
    p.add_argument("--flow", choices=["book", "hold_pay"], default="book")
    p.add_argument("--spread", action="store_true", help="no contention: each user picks a different seat")
    p.add_argument("--deadlock", action="store_true", help="half the users lock 2 seats in reverse order")
    p.add_argument("--ramp", type=float, default=0.0, help="spread start times over N seconds")
    p.add_argument("--mutex", choices=config.MUTEX_MODES, help="set the mutex mode before the rush")
    p.add_argument("--reset", action="store_true", help="reset the seat map before the rush")
    p.add_argument("--url", default=config.DISPATCHER_URL)
    p.add_argument("--out", help="write the summary JSON here")
    a = p.parse_args()

    cfg = RushConfig(users=a.users, show_id=a.show, hot_seats=a.hot_seats, seats_per_user=a.seats_per_user,
                     flow=a.flow, spread=a.spread, deadlock=a.deadlock, ramp_seconds=a.ramp, base_url=a.url)

    async def go() -> dict:
        async with httpx.AsyncClient(base_url=a.url, timeout=20) as c:
            if a.reset:
                (await c.post("/api/admin/reset")).raise_for_status()
            if a.mutex:
                (await c.post("/api/admin/settings", json={"mutex_mode": a.mutex})).raise_for_status()
        return await run_rush(cfg)

    summary = asyncio.run(go())
    _print(summary)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)


if __name__ == "__main__":
    main()
