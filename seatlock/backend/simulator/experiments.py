"""Run every experiment from the "Expected Results" section and save the numbers.

    python -m simulator.experiments                 # cluster must be running (run_cluster.py)
    python -m analysis.plot_results                 # turn the JSON into graphs

Experiments
  1. double bookings: mutex none vs centralized vs Ricart-Agrawala (200 users, 10 hot seats)
  2. messages per booking: centralized vs Ricart-Agrawala (from the same runs)
  3. requests per server: round robin (fixed split) vs work pool, with S1 overloaded
  4. crash the coordinator mid-rush: time to detect + elect a new one, booking continues
  5. crash the primary mid-rush: bookings confirmed to customers but lost (target: 0)
  6. drop replies on one server: retries are recognised, nobody is charged twice
  7. abandoned hold: seats return to free after T
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import time
import uuid

import httpx

from common import config

from .rush import RushConfig, run_rush

DEFAULTS = {**config.DEFAULT_SETTINGS, "lb_mode": "work_pool", "attempt_timeout": config.ATTEMPT_TIMEOUT}


class Cluster:
    def __init__(self, url: str) -> None:
        self.url = url
        self.c = httpx.AsyncClient(base_url=url, timeout=60)

    async def view(self) -> dict:
        return (await self.c.get("/api/admin/servers")).json()

    async def wait_ready(self, timeout: float = 60.0, need_all: bool = True) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                v = await self.view()
                alive = [s for s in v["servers"] if s["alive"]]
                if v["coordinator"] and v["primary"] and (not need_all or len(alive) == len(v["servers"])):
                    if all(s["coordinator"] == v["coordinator"] for s in alive):
                        return v
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1.0)
        raise RuntimeError("cluster not ready -- is run_cluster.py running?")

    async def settings(self, **kw) -> None:
        (await self.c.post("/api/admin/settings", json=kw)).raise_for_status()

    async def reset(self) -> None:
        (await self.c.post("/api/admin/reset")).raise_for_status()
        await asyncio.sleep(0.5)

    async def post(self, path: str, **kw) -> dict:
        r = await self.c.post(path, **kw)
        r.raise_for_status()
        return r.json()

    async def get(self, path: str, **kw) -> dict:
        r = await self.c.get(path, **kw)
        r.raise_for_status()
        return r.json()


async def exp_double_booking(cl: Cluster, users: int) -> tuple[list, list]:
    rows, msgs = [], []
    for mode in ("none", "centralized", "ricart_agrawala"):
        await cl.reset()
        await cl.settings(mutex_mode=mode, ordered_locking=True, process_delay_ms=20, lb_mode="work_pool")
        s = await run_rush(RushConfig(users=users, hot_seats=10, base_url=cl.url, seed=42))
        print(f"  [{mode:>16}] succeeded={s['succeeded']:>3}  double-booked seats={s['double_booked_seats']}  "
              f"extra bookings={s['new_double_bookings']}  {s['duration_s']}s")
        rows.append({"mutex_mode": mode, "users": users, "succeeded": s["succeeded"],
                     "double_booked_seats": s["double_booked_seats"], "extra_bookings": s["new_double_bookings"],
                     "duration_s": s["duration_s"], "p95_ms": s["latency_ms"]["p95"]})
        if mode != "none":
            m = (s["messages"] or {}).get(mode, {})
            msgs.append({"mutex_mode": mode, **m})
            print(f"  [{mode:>16}] messages per booking = {m.get('per_booking')}")
    return rows, msgs


async def exp_load_balance(cl: Cluster, users: int, slow_server: int, slow_ms: int) -> list:
    rows = []
    await cl.post(f"/api/admin/servers/{slow_server}/slow", params={"ms": slow_ms})
    try:
        for lb in ("round_robin", "work_pool"):
            await cl.reset()
            await cl.settings(mutex_mode="centralized", lb_mode=lb)
            s = await run_rush(RushConfig(users=users, spread=True, base_url=cl.url, seed=7))
            print(f"  [{lb:>11}] served_by={s['served_by']}  duration={s['duration_s']}s  p95={s['latency_ms']['p95']}ms")
            rows.append({"lb_mode": lb, "slow_server": slow_server, "slow_ms": slow_ms, "served_by": s["served_by"],
                         "duration_s": s["duration_s"], "p50_ms": s["latency_ms"]["p50"],
                         "p95_ms": s["latency_ms"]["p95"]})
    finally:
        await cl.post(f"/api/admin/servers/{slow_server}/slow", params={"ms": 0})
        await cl.settings(lb_mode="work_pool")
    return rows


async def _crash_during_rush(cl: Cluster, role: str, users: int) -> dict:
    await cl.reset()
    await cl.settings(mutex_mode="centralized", lb_mode="work_pool")
    v = await cl.wait_ready()
    victim = v[role]
    before = len((await cl.get("/api/admin/results"))["measurements"])
    rush = asyncio.create_task(run_rush(RushConfig(users=users, spread=True, ramp_seconds=12, base_url=cl.url)))
    await asyncio.sleep(3)
    print(f"  crashing {role} S{victim} mid-rush…")
    await cl.post(f"/api/admin/servers/{victim}/crash")
    s = await rush

    measurement = None
    deadline = time.time() + 40
    while time.time() < deadline:
        ms = (await cl.get("/api/admin/results"))["measurements"]
        if len(ms) > before:
            measurement = ms[-1]
            break
        await asyncio.sleep(1)

    bookings = (await cl.get("/api/admin/bookings"))["bookings"]
    stored = {b["booking_id"] for b in bookings}
    confirmed = s["confirmed_booking_ids"]
    lost = [b for b in confirmed if b not in stored]
    print(f"  confirmed={len(confirmed)} stored={len(stored)} lost={len(lost)}  measurement={measurement}")

    await cl.post(f"/api/admin/servers/{victim}/restart")
    await cl.wait_ready(timeout=60)
    return {"role": role, "victim": victim, "users": users, "succeeded": s["succeeded"], "failed": s["failed"],
            "errors": s["errors"], "confirmed": len(confirmed), "lost_confirmed_bookings": len(lost),
            "measurement": measurement}


async def exp_duplicate_retry(cl: Cluster, n: int) -> dict:
    await cl.reset()
    await cl.settings(mutex_mode="centralized", attempt_timeout=3.0)
    v = await cl.wait_ready()
    victim = next(s["id"] for s in v["servers"] if s["alive"] and s["id"] not in (v["primary"],))
    await cl.post(f"/api/admin/servers/{victim}/drop-replies", params={"on": "true"})
    retried = 0
    try:
        seats = [f"C-{i}" for i in range(1, n + 1)]

        async def one(seat: str) -> dict:
            r = await cl.c.post("/api/book", json={"request_id": uuid.uuid4().hex, "customer_id": f"dup-{seat}",
                                                   "show_id": "show-1", "seats": [seat]})
            return r.json()

        results = await asyncio.gather(*(one(s) for s in seats))
        retried = sum(1 for r in results if (r.get("_meta") or {}).get("retried"))
    finally:
        await cl.post(f"/api/admin/servers/{victim}/drop-replies", params={"on": "false"})
        await cl.settings(attempt_timeout=DEFAULTS["attempt_timeout"])
    await asyncio.sleep(1)
    bookings = (await cl.get("/api/admin/bookings"))["bookings"]
    per_request = collections.Counter(b["request_id"] for b in bookings)
    stats = await cl.get("/api/admin/stats")
    out = {"requests": n, "drop_server": victim, "retried_on_other_server": retried,
           "duplicates_recognised": stats["duplicates_recognised"],
           "requests_processed_twice": sum(1 for c in per_request.values() if c > 1),
           "duplicate_charges": stats["duplicate_charges"]}
    print(f"  {out}")
    return out


async def exp_hold_expiry(cl: Cluster, ttl: float) -> dict:
    await cl.reset()
    await cl.settings(hold_ttl=ttl)
    try:
        h = await cl.post("/api/hold", json={"request_id": uuid.uuid4().hex, "customer_id": "abandoner",
                                             "show_id": "show-2", "seats": ["E-5", "E-6"]})
        t0 = time.time()
        freed_after = None
        while time.time() - t0 < ttl + 10:
            seats = (await cl.get("/api/shows/show-2/seats"))["seats"]
            st = {s["seat_id"]: s["state"] for s in seats}
            if st["E-5"] == "free" and st["E-6"] == "free":
                freed_after = round(time.time() - t0, 2)
                break
            await asyncio.sleep(0.5)
    finally:
        await cl.settings(hold_ttl=DEFAULTS["hold_ttl"])
    out = {"hold_ttl_s": ttl, "held_ok": h.get("ok"), "freed_after_s": freed_after}
    print(f"  {out}")
    return out


async def main_async(a: argparse.Namespace) -> dict:
    cl = Cluster(a.url)
    print("Waiting for the cluster…")
    await cl.wait_ready()
    out: dict = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "servers": len(config.SERVERS)}
    try:
        print("1-2. Double bookings and messages per booking")
        out["double_booking"], out["messages"] = await exp_double_booking(cl, a.users)
        print("3. Load balancing")
        out["load_balance"] = await exp_load_balance(cl, a.users + 100, slow_server=1, slow_ms=a.slow_ms)
        if not a.skip_crash:
            print("4. Coordinator crash")
            out["coordinator_crash"] = await _crash_during_rush(cl, "coordinator", 150)
            print("5. Primary crash")
            out["primary_crash"] = await _crash_during_rush(cl, "primary", 150)
        print("6. Dropped replies / duplicate retry")
        out["duplicate_retry"] = await exp_duplicate_retry(cl, 12)
        print("7. Abandoned hold")
        out["hold_expiry"] = await exp_hold_expiry(cl, ttl=5.0)
    finally:
        await cl.settings(**{k: DEFAULTS[k] for k in ("mutex_mode", "ordered_locking", "process_delay_ms", "lb_mode")})
        await cl.c.aclose()
    out["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Run all SeatLock experiments")
    p.add_argument("--url", default=config.DISPATCHER_URL)
    p.add_argument("--users", type=int, default=200)
    p.add_argument("--slow-ms", type=int, default=300)
    p.add_argument("--skip-crash", action="store_true", help="skip the crash experiments")
    p.add_argument("--out", default=str(config.RESULTS_DIR / "experiments.json"))
    a = p.parse_args()
    out = asyncio.run(main_async(a))
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"\nSaved {a.out}")


if __name__ == "__main__":
    main()
