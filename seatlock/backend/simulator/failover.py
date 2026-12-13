"""Failover simulation: steady traffic, a scheduled crash, traffic redirection and recovery.

Timeline (defaults):
    0 s   customers start arriving at `rate` per second. Each one views a show's seats and
          books one free seat, so the work pool spreads requests over all live servers.
    10 s  the target server (coordinator / primary / backup / a fixed ID) is crashed.
          Requests it was working on fail, and the dispatcher retries them on another server
          ("redirected"). Heartbeats detect the crash, a ring election and primary promotion follow.
    25 s  the crashed server is restarted; it copies a snapshot from the primary and rejoins.
    40 s  traffic stops; the summary compares the phases.

Run from the dashboard ("Failover simulation"), or:
    python -m simulator.failover --target coordinator --rate 8 --duration 40
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import statistics
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Callable

import httpx

from common import config

TARGETS = ("coordinator", "primary", "backup")


@dataclass
class FailoverConfig:
    duration_s: float = 40.0
    rate: float = 8.0                   # new customers per second (each: view seats + book one seat)
    crash_at_s: float = 10.0
    restart_at_s: float | None = 25.0   # None: leave the server down
    target: str = "coordinator"         # coordinator | primary | backup | "1" | "2" | "3"
    timeout: float = 60.0
    base_url: str = config.DISPATCHER_URL

    def validate(self) -> None:
        if not 10 <= self.duration_s <= 180:
            raise ValueError("duration_s must be between 10 and 180")
        if not 0.5 <= self.rate <= 40:
            raise ValueError("rate must be between 0.5 and 40 customers per second")
        if not 0 < self.crash_at_s < self.duration_s:
            raise ValueError("crash_at_s must fall inside the run")
        if self.restart_at_s is not None and not self.crash_at_s < self.restart_at_s < self.duration_s:
            raise ValueError("restart_at_s must fall between the crash and the end of the run")
        if self.target not in TARGETS and not (self.target.isdigit() and int(self.target) in config.SERVERS):
            raise ValueError(f"target must be one of {TARGETS} or a server ID {sorted(config.SERVERS)}")


def roles_of(sid: int, view: dict) -> list[str]:
    roles = [r for r in TARGETS if view.get(r) == sid]
    return roles or ["worker"]


def resolve_target(target: str, view: dict) -> int:
    sid = view.get(target) if target in TARGETS else int(target)
    if sid is None:
        raise RuntimeError(f"the cluster has no {target} right now")
    return sid


async def run_failover(cfg: FailoverConfig, emit: Callable[[dict], None] | None = None) -> dict:
    cfg.validate()
    emit = emit or (lambda e: print(json.dumps({k: v for k, v in e.items() if k != "summary"})))
    loop = asyncio.get_running_loop()
    records: list[dict] = []
    marks: dict[str, Any] = {"crash": None, "restart": None, "rejoined": None}
    t0 = 0.0

    def now() -> float:
        return loop.time() - t0

    def phase_at(t: float) -> str:
        if marks["crash"] is None or t < marks["crash"]:
            return "before"
        if marks["restart"] is None or t < marks["restart"]:
            return "outage"
        return "after"

    async with httpx.AsyncClient(base_url=cfg.base_url, timeout=cfg.timeout,
                                 limits=httpx.Limits(max_connections=200)) as c:
        view = (await c.get("/api/admin/servers")).json()
        down = [s["id"] for s in view["servers"] if not s["alive"]]
        if down:
            raise RuntimeError(f"{', '.join(f'S{d}' for d in down)} not running: start every server first")
        planned = resolve_target(cfg.target, view)
        settings = (await c.get("/api/admin/settings")).json()["settings"]
        stats_before = (await c.get("/api/admin/stats")).json()
        shows = [s["show_id"] for s in (await c.get("/api/shows")).json()["shows"]]
        free: dict[str, collections.deque[str]] = {}
        for show in shows:
            seats = (await c.get(f"/api/shows/{show}/seats")).json()["seats"]
            free[show] = collections.deque(s["seat_id"] for s in seats if s["state"] == "free")

        async def call(kind: str, method: str, path: str, body: dict | None = None) -> None:
            rec: dict[str, Any] = {"kind": kind, "t": round(now(), 3)}
            try:
                r = await c.request(method, path, json=body)
                data = r.json()
                meta = (data.get("_meta") or {}) if isinstance(data, dict) else {}
                rec.update(status=r.status_code, served_by=meta.get("served_by"),
                           attempts=meta.get("attempts", 1), failed_servers=meta.get("failed_servers") or [])
            except (httpx.HTTPError, ValueError) as e:
                rec.update(status=None, served_by=None, attempts=0, failed_servers=[], error=type(e).__name__)
            rec["t_done"] = round(now(), 3)
            rec["phase"] = phase_at(rec["t"])
            records.append(rec)

        async def customer(i: int) -> None:
            show = shows[i % len(shows)]
            await call("browse", "GET", f"/api/shows/{show}/seats")
            if free[show]:
                await call("book", "POST", "/api/book", {
                    "request_id": uuid.uuid4().hex, "customer_id": f"fo-{i:05d}",
                    "show_id": show, "seats": [free[show].popleft()]})

        async def sleep_until(t: float) -> None:
            await asyncio.sleep(max(0.0, t - now()))

        crash_info: dict[str, Any] = {}

        async def scenario() -> None:
            await sleep_until(cfg.crash_at_s)
            v = (await c.get("/api/admin/servers")).json()
            sid = resolve_target(cfg.target, v)  # roles may have moved since the start
            crash_info.update(server=sid, roles=roles_of(sid, v), wall=time.time())
            await c.post(f"/api/admin/servers/{sid}/crash")
            await asyncio.sleep(0.35)  # the server exits 0.3 s after acknowledging the crash command
            marks["crash"] = round(now(), 2)
            emit({"status": "phase", "wall": round(time.time(), 2), "kind": "crash", "phase": "outage", "t": marks["crash"], "server": sid,
                  "message": f"S{sid} crashed ({', '.join(crash_info['roles'])}): traffic moves to the other servers"})
            if cfg.restart_at_s is None:
                return
            await sleep_until(cfg.restart_at_s)
            r = await c.post(f"/api/admin/servers/{sid}/restart")
            marks["restart"] = round(now(), 2)
            emit({"status": "phase", "wall": round(time.time(), 2), "kind": "restart", "phase": "after", "t": marks["restart"], "server": sid,
                  "message": f"S{sid} restarting" + ("" if r.status_code == 200 else f" failed: {r.text[:120]}")})
            while now() < cfg.duration_s + 20:
                await asyncio.sleep(0.5)
                v = (await c.get("/api/admin/servers")).json()
                card = next(s for s in v["servers"] if s["id"] == sid)
                others = [s["last_seq"] or 0 for s in v["servers"] if s["alive"] and s["id"] != sid]
                if card["alive"] and card["last_seq"] is not None and card["last_seq"] >= max(others, default=0):
                    marks["rejoined"] = round(now(), 2)
                    emit({"status": "phase", "wall": round(time.time(), 2), "kind": "rejoined", "phase": "after", "t": marks["rejoined"], "server": sid,
                          "message": f"S{sid} is back and in sync (replica seq {card['last_seq']})"})
                    return

        async def progress() -> None:
            while True:
                await asyncio.sleep(1.0)
                done = [r for r in records]
                emit({"status": "progress", "t": round(now(), 1), "phase": phase_at(now()),
                      "sent": sent, "answered": sum(1 for r in done if r["served_by"] is not None),
                      "failed": sum(1 for r in done if r["served_by"] is None),
                      "redirected": sum(1 for r in done if r["served_by"] is not None and r["failed_servers"])})

        emit({"status": "running", "config": {k: v for k, v in asdict(cfg).items() if k != "base_url"},
              "target": planned, "roles": roles_of(planned, view)})
        t0 = loop.time()
        sent = 0
        scen = asyncio.create_task(scenario())
        prog = asyncio.create_task(progress())
        customers: list[asyncio.Task] = []
        try:
            n = int(cfg.duration_s * cfg.rate)
            for i in range(n):
                await sleep_until(i / cfg.rate)
                customers.append(asyncio.create_task(customer(i)))
                sent += 1
            await asyncio.gather(*customers)
            await scen
        finally:
            prog.cancel()
            scen.cancel()
            for t in customers:
                t.cancel()
        end = round(now(), 2)

        # The dispatcher times the election / promotion for every injected crash; pick ours up.
        measurement = None
        for _ in range(30):
            res = (await c.get("/api/admin/results")).json()
            measurement = next((m for m in reversed(res.get("measurements", []))
                                if m["server"] == crash_info.get("server")
                                and abs(m["t_crash"] - crash_info.get("wall", 0)) < 5), None)
            if measurement:
                break
            await asyncio.sleep(0.5)
        stats_after = (await c.get("/api/admin/stats")).json()

    return summarize(cfg, settings, records, marks, crash_info, measurement, end, stats_before, stats_after)


def summarize(cfg: FailoverConfig, settings: dict, records: list[dict], marks: dict, crash: dict,
              measurement: dict | None, end: float, before: dict, after: dict) -> dict:
    sids = sorted(config.SERVERS)
    bounds = {"before": (0.0, marks["crash"] or end),
              "outage": (marks["crash"], marks["restart"] or end),
              "after": (marks["restart"], end)}
    phases = []
    for name, (start, stop) in bounds.items():
        if start is None:
            continue
        rows = [r for r in records if r["phase"] == name]
        answered = [r for r in rows if r["served_by"] is not None]
        lat = [1000 * (r["t_done"] - r["t"]) for r in answered]
        by_server = collections.Counter(r["served_by"] for r in answered)
        phases.append({
            "name": name, "from_s": round(start, 1), "to_s": round(stop, 1),
            "requests": len(rows), "answered": len(answered), "failed": len(rows) - len(answered),
            "redirected": sum(1 for r in answered if r["failed_servers"]),
            "by_server": {str(s): by_server.get(s, 0) for s in sids},
            "avg_latency_ms": round(statistics.mean(lat), 1) if lat else None,
            "throughput_rps": round(len(answered) / (stop - start), 1) if stop and stop > start else None,
        })

    redirects = collections.Counter(f"S{f}→S{r['served_by']}" for r in records
                                    if r["served_by"] is not None for f in r["failed_servers"])
    done = sorted(r["t_done"] for r in records if r["served_by"] is not None)
    max_gap = max((b - a for a, b in zip(done, done[1:])), default=0.0)

    timeline = []
    for sec in range(int(end) + 1):
        rows = [r for r in records if int(r["t_done"]) == sec]
        row: dict[str, Any] = {"t": sec}
        for s in sids:
            row[f"S{s}"] = sum(1 for r in rows if r["served_by"] == s)
        row["failed"] = sum(1 for r in rows if r["served_by"] is None)
        row["redirected"] = sum(1 for r in rows if r["served_by"] is not None and r["failed_servers"])
        timeline.append(row)

    extra_before, extra_after = before.get("extra_bookings"), after.get("extra_bookings")
    answered = [r for r in records if r["served_by"] is not None]
    return {
        "when": time.strftime("%Y-%m-%d %H:%M:%S"),
        "config": {k: v for k, v in asdict(cfg).items() if k != "base_url"},
        "lb_mode": settings.get("lb_mode"),
        "mutex_mode": settings.get("mutex_mode"),
        "server": crash.get("server"),
        "roles": crash.get("roles", []),
        "crash_at_s": marks["crash"],
        "restart_at_s": marks["restart"],
        "rejoined_at_s": marks["rejoined"],
        "detect_s": (measurement or {}).get("detect_s"),
        "recovered_after_s": (measurement or {}).get("recovered_after_s"),
        "new_coordinator": (measurement or {}).get("new_coordinator"),
        "new_primary": (measurement or {}).get("new_primary"),
        "duration_s": end,
        "requests": len(records),
        "answered": len(answered),
        "failed": len(records) - len(answered),
        "redirected": sum(1 for r in answered if r["failed_servers"]),
        "bookings": sum(1 for r in records if r["kind"] == "book" and r.get("status") == 200),
        "redirects": dict(redirects),
        "max_gap_s": round(max_gap, 2),
        "phases": phases,
        "timeline": timeline,
        "new_double_bookings": (extra_after - extra_before)
        if isinstance(extra_after, int) and isinstance(extra_before, int) else None,
    }


def _print(s: dict) -> None:
    # Plain ASCII: the Windows console (cp1252) cannot print arrows or middle dots.
    redirects = ", ".join(f"{k.replace(chr(0x2192), '->')} x{n}" for k, n in s["redirects"].items()) or "none"
    print(f"\nCrashed S{s['server']} ({', '.join(s['roles'])}) at {s['crash_at_s']} s"
          + (f", restarted at {s['restart_at_s']} s, back in sync at {s['rejoined_at_s']} s" if s["restart_at_s"] else ""))
    print(f"Detected after {s['detect_s']} s | new roles after {s['recovered_after_s']} s | "
          f"coordinator S{s['new_coordinator']} | primary S{s['new_primary']}")
    print(f"{s['requests']} requests: {s['answered']} answered, {s['failed']} failed, "
          f"{s['redirected']} redirected {redirects} | longest gap {s['max_gap_s']} s")
    for p in s["phases"]:
        share = " ".join(f"S{k}:{v}" for k, v in p["by_server"].items())
        print(f"  {p['name']:<7} {p['from_s']:>5}-{p['to_s']:<5} s  {p['answered']:>4}/{p['requests']:<4} ok  "
              f"{p['failed']:>3} failed  {p['redirected']:>3} redirected  {share}  avg {p['avg_latency_ms']} ms")


def main() -> None:
    p = argparse.ArgumentParser(description="SeatLock failover simulation")
    p.add_argument("--target", default="coordinator", help="coordinator | primary | backup | server ID")
    p.add_argument("--rate", type=float, default=8.0, help="new customers per second")
    p.add_argument("--duration", type=float, default=40.0)
    p.add_argument("--crash-at", type=float, default=10.0)
    p.add_argument("--restart-at", type=float, default=25.0, help="negative: leave the server down")
    p.add_argument("--url", default=config.DISPATCHER_URL)
    p.add_argument("--out", help="write the summary JSON here")
    a = p.parse_args()
    cfg = FailoverConfig(duration_s=a.duration, rate=a.rate, crash_at_s=a.crash_at,
                         restart_at_s=None if a.restart_at < 0 else a.restart_at, target=a.target, base_url=a.url)
    summary = asyncio.run(run_failover(cfg))
    _print(summary)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)


if __name__ == "__main__":
    main()
