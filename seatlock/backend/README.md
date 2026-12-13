# SeatLock backend

Fault-tolerant movie ticket booking: 3 booking servers + a work-pool dispatcher, written
with FastAPI, httpx, asyncio and SQLite. All the distributed-systems logic (Lamport clocks,
mutual exclusion, ring election, heartbeats, primary–backup, duplicate protection, hold
expiry) is implemented in this folder. Nothing comes from a ready-made library.

## Setup

```powershell
cd seatlock\backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```powershell
python run_cluster.py --fresh      # or .\run_all.ps1 --fresh   (Linux/macOS: ./run_all.sh --fresh)
```

This starts the dispatcher on **:8000** and servers **S1–S3 on :8001–8003**. Each process's
output goes to `logs/*.out`. Every server's events go to `logs/server_N.jsonl` (JSON Lines,
with Lamport timestamps). Seat maps are stored in `data/server_N.db`. Press Ctrl+C to stop.

On startup S1 is the **primary** and S2 the **backup**. The ring election picks the highest
live ID (S3) as **coordinator**. Swagger docs: http://127.0.0.1:8000/docs (dispatcher) and
http://127.0.0.1:8001/docs (a server).

To run a single process by hand: `python -m server.main --id 2`, `python -m dispatcher.main`.

Several laptops: set the same `SEATLOCK_SERVERS="1=http://IP1:8001,2=http://IP2:8002,3=http://IP3:8003"`
and `SEATLOCK_DISPATCHER_URL=http://IPd:8000` on every machine, and start each server with `--host 0.0.0.0`.
All tunables are in [common/config.py](common/config.py).

## Folder layout

| Path | What it does |
|---|---|
| `common/config.py` | Cluster addresses, timeouts, default settings |
| `server/main.py` | FastAPI app for one booking server (all endpoints) |
| `server/node.py` | Shared state: roles, liveness, startup and reactions to crashes |
| `server/lamport.py` | `LamportClock`: `tick()` / `update(ts)` |
| `server/eventlog.py` | `logging` to JSON Lines, plus live event push to the dispatcher |
| `server/mutex.py` | Centralized mutex and Ricart–Agrawala, with ordered locking and deadlock timeout |
| `server/election.py` | Ring election (ELECTION / COORDINATOR messages, skips dead servers) |
| `server/heartbeat.py` | Heartbeat every 2 s; a server is marked dead after 3 misses |
| `server/replication.py` | Primary–backup, sequence numbers, snapshot sync, role failover |
| `server/holds.py` | Hold expiry background task |
| `server/booking.py` | Hold / pay / cancel / book, with `request_id` duplicate protection |
| `server/storage.py` | SQLite seat map and replicated operations |
| `dispatcher/main.py` | Public REST API, admin API, `/ws` WebSocket |
| `dispatcher/workpool.py` | Work-pool and round-robin load balancing, retry on another server |
| `simulator/rush.py` | 200-user rush (asyncio + httpx) |
| `simulator/locustfile.py` | Locust load test |
| `simulator/experiments.py` | Runs every experiment and writes `analysis/results/experiments.json` |
| `analysis/plot_results.py` | Graphs, a Lamport-ordered event CSV and a summary table |
| `tests/` | `pytest` unit tests (clock, storage) |

## How the pieces fit

- **Booking a seat:** dispatcher → any server → duplicate check at the primary → lock the
  seats (none / centralized / Ricart–Agrawala) → read the seat state from the primary →
  commit through the primary → the primary waits for the backup's ack → reply.
- **Double booking demo:** with `mutex_mode=none`, two servers can both read "free" during
  the `process_delay_ms` window and both commit. The `bookings` table then has 2 rows for
  one seat, and the counter shows it.
- **Deadlock demo:** `ordered_locking=false` plus `rush --deadlock`. Customers lock
  [A-1, A-2] and [A-2, A-1] in opposite orders. `lock_timeout` detects the stall
  (`DEADLOCK_SUSPECTED` events). Sorted lock order fixes it.
- **Coordinator crash:** heartbeats miss 3 times → `CRASH_DETECTED` → ring election →
  `COORDINATOR` circulated → the new coordinator rebuilds the lock table from live holders.
- **Primary crash:** the coordinator promotes the backup and picks a new backup, which
  copies a snapshot. Confirmed bookings were already acked by the backup, so none are lost.
- **Lost reply:** `drop-replies` makes a server do the work but never answer. The
  dispatcher times out and retries on another server with the same `request_id`. That
  server returns the original result, so the customer is charged once.
- **Abandoned hold:** holds expire after `hold_ttl` seconds. The primary frees them and
  the change reaches every screen over `/ws`.

## Running the demo / experiments

```powershell
python -m simulator.rush --users 200 --mutex none --reset          # double bookings appear
python -m simulator.rush --users 200 --mutex centralized --reset   # zero
python -m simulator.rush --users 200 --mutex distributed --reset
python -m simulator.experiments     # all scenarios, ~3–4 minutes, needs all 3 servers up
python -m simulator.failover --target coordinator --rate 8   # steady traffic, crash at 10 s, restart at 25 s
python -m analysis.plot_results     # graphs -> analysis/results/
locust -f simulator/locustfile.py --host http://127.0.0.1:8000
pytest
```

---

## API contract for the frontend

The frontend only talks to the **dispatcher** (`http://127.0.0.1:8000`, CORS is open).
Each response body is the booking server's JSON plus
`"_meta": {"served_by": 2, "attempts": 1, "retried": false, "failed_servers": []}`.

**Always send your own `request_id`** (e.g. `crypto.randomUUID()`) and **reuse it when you
retry** the same action. That is what prevents duplicate bookings and double charges.

### Customer

| Method & path | Body | Returns |
|---|---|---|
| `GET /api/shows` | – | `{shows: [{show_id, movie, starts_at, hall, price, free, held, booked, total}]}` |
| `GET /api/shows/{show_id}/seats` | – | `{show, hold_ttl, seats: [{seat_id, row_label, number, section, state, customer_id, hold_id}]}` |
| `POST /api/hold` | `{request_id, customer_id, show_id, seats: ["A-1"]}` | `{ok, hold_id, seats, amount, expires_at, hold_ttl}` or `{ok: false, error, message}` |
| `POST /api/pay` | `{request_id, customer_id, hold_id}` | `{ok, status: "booked", booking_ids, payment_id, amount}` |
| `POST /api/cancel` | `{request_id, customer_id, hold_id}` | `{ok, status: "cancelled"}` |
| `POST /api/book` | same as hold | hold and pay in one step |
| `GET /api/holds/{hold_id}` | – | `{hold}` |
| `GET /api/customers/{customer_id}/bookings` | – | `{bookings}` |

Seat `state` is `free` · `held` · `booked`. A seat that is `held` by your own `customer_id`
is "your selection". `expires_at` is a Unix time in seconds, used for the hold timer.
Error codes: `seat_unavailable`, `hold_expired`, `already_paid`, `lock_timeout`,
`unavailable` (HTTP 503, all servers failed). `duplicate: true` means this was a retry
and you are getting the original result.

### Admin

| Method & path | Purpose |
|---|---|
| `GET /api/admin/servers` | status cards: `{servers: [{id, alive, roles, clock, inflight, completed, drop_replies, slow_ms…}], coordinator, primary, backup}` |
| `GET/POST /api/admin/settings` | `mutex_mode` (`none`/`centralized`/`distributed`), `ordered_locking`, `process_delay_ms`, `hold_ttl`, `lock_timeout`, `lb_mode` (`work_pool`/`round_robin`), `attempt_timeout`, `max_attempts` |
| `POST /api/admin/servers/{id}/crash` | "Crash S2" (the process exits) |
| `POST /api/admin/servers/{id}/restart` | starts the process again (same machine only) |
| `POST /api/admin/servers/{id}/drop-replies?on=true` | "Drop replies on S3" |
| `POST /api/admin/servers/{id}/slow?ms=300` | overload one server |
| `POST /api/admin/rush` | `{users: 200, hot_seats: 10, flow: "book"\|"hold_pay", spread, deadlock, ramp_seconds}` |
| `GET /api/admin/stats` | double-booking counter, messages per booking per mode, duplicates recognised, retries |
| `GET /api/admin/results` | finished rushes + crash/election measurements |
| `GET /api/admin/events?limit=300` | event log sorted by Lamport timestamp |
| `GET /api/admin/lamport?limit=300&q=A-5` | every Lamport clock change (local / send / receive, before → after, received ts) on all servers, in (timestamp, server) order |
| `POST /api/admin/failover` | failover simulation: `{target: "coordinator"\|"primary"\|"backup"\|"1".., rate: 8, duration_s: 40, crash_at_s: 10, restart_at_s: 25\|null}`; progress and summary on the `failover` WebSocket topic |
| `GET /api/admin/load` | requests per server per second (last 10 minutes) |
| `POST /api/admin/reset` | clear the seat map on every server (`?clear_results=true` also clears results) |

### WebSocket `ws://127.0.0.1:8000/ws?topics=seats,servers,events,election,load,retry,rush,measurement,settings,failover`

Leave out `topics` to get everything. The customer app usually only needs `seats,retry`.
The first message is `{"type": "hello", settings, servers, coordinator, primary, backup, events, load, results}`.
After that:

| `type` | Payload |
|---|---|
| `seats` | `updates: [{show_id, seat_id, state, customer_id, hold_id, ts}]`. `seat_id: "*"`, `state: "reset"` means reload the map |
| `servers` | same shape as `GET /api/admin/servers`, every second |
| `events` | `events: [{ts, server, event, msg, show_id, seat, wall, …}]`. Sort by `(ts, server)` for the Lamport-ordered log |
| `election` | the `ELECTION_START / ELECTION / ELECTION_SKIP / ELECTION_DONE / COORDINATOR / CRASH_DETECTED / PROMOTE / ROLES` subset, used to animate the ring (`ids`, `to`, `winner`) |
| `load` | `sample: {t, servers: {"1": {completed, inflight, alive}}, queued}`, every second |
| `retry` | `{request_id, failed_server, message: "Server S2 did not answer…; retrying on another server…"}` |
| `rush` | `{status: "running" \| "done" \| "error", summary}` |
| `measurement` | `{server, was_coordinator, was_primary, detect_s, recovered_after_s, new_coordinator, new_primary}` |
| `settings` | `{settings}` after a change |

Event names you will see: `REQUEST, MUTEX_REQUEST, MUTEX_GRANT, MUTEX_QUEUE, MUTEX_OK, MUTEX_DEFER,
MUTEX_ENTER, MUTEX_RELEASE, HELD, BOOKED, REJECTED, DUPLICATE, EXPIRED, CANCELLED, DROP_REPLY,
DEADLOCK_SUSPECTED, CRASH, CRASH_DETECTED, PEER_ALIVE, ELECTION_*, COORDINATOR, PROMOTE, ROLES, SYNC, CONFIG`.

## Not implemented

- The token ring for the premium section (marked optional in the spec).
- Split-brain handling under network partitions (out of scope: only crash failures are simulated).
