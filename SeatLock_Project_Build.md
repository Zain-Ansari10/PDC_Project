# SeatLock — A Fault-Tolerant Movie Ticket Booking System

**Course:** Parallel and Distributed Computing (CSC-418)
**Project type:** Group project

---

## 1. Overview

SeatLock is a distributed movie ticket booking system that keeps selling tickets correctly even when servers crash, messages are lost or thousands of customers try to book at the same moment. It applies synchronization, mutual exclusion, logical clocks, election algorithms, load balancing and fault-tolerance techniques from the course to a familiar real-world problem.

---

## 2. Problem Statement

When a much-awaited movie opens for booking, thousands of people try to get seats at the same moment. To cope with the rush, the cinema's booking website runs on several servers, all selling from the same seat map. Under this pressure the site often crashes or misbehaves, and the result is a bad experience for customers and lost money for the cinema:

- **The same seat is sold twice.** Two customers pick the same seat at the same moment on different servers, and both get a confirmation.
- **Some servers are overloaded while others sit idle.** Too many customers land on one server, which slows down and crashes, while other servers have spare capacity.
- **A server crashes in the middle of a booking.** The customer doesn't know whether their booking went through, whether they were charged, or whether they should try again.
- **Retrying causes duplicate bookings.** A customer's confirmation is lost, so they press "Book" again and end up paying twice.
- **Abandoned seats stay locked.** A customer selects seats and then closes the app or loses connection. The seats stay "on hold" forever.
- **The main server goes down.** If the server that coordinates bookings crashes, the whole site stops selling tickets.

**Goal:** design and build a distributed booking system that **sells every seat exactly once and keeps working when servers crash or messages are lost**.

---

## 3. Objectives

1. Make sure no seat can ever be booked by two customers, using **mutual exclusion** and **Lamport timestamps**.
2. Spread incoming requests evenly across servers so no single server is overloaded (**load balancing**).
3. Keep bookings safe when a server crashes, using a **primary–backup** copy of the seat map.
4. Automatically choose a new coordinating server if the current one fails (**election algorithm**).
5. Prevent duplicate bookings when a customer retries after a lost response.
6. Release seats that have been held but not paid for within a time limit.

---

## 4. Course Concepts Applied

| Feature | What it does | Lecture |
|---|---|---|
| Lamport logical clocks | Every request carries a Lamport timestamp. Conflicts on the same seat are resolved by the smaller timestamp, with server ID breaking ties. | 10 |
| Centralized mutual exclusion | A coordinator grants each seat to one server at a time and queues the other requests. | 10 |
| Distributed mutual exclusion | Ricart–Agrawala: broadcast (seat, server ID, timestamp), wait for OK from all, lowest timestamp wins. | 10 |
| Token ring *(optional)* | A token passes around the servers; only the holder may sell from the premium section. | 10 |
| Ring election | If the coordinator crashes, the servers elect a new one using the ring algorithm. | 10 |
| Concurrency problems | Demonstrate race conditions (double booking) and deadlock without locking, then fix them. | 11 |
| Work pool load balancing | The dispatcher queues requests; whichever server is free takes the next one. | 12, 14 |
| Crash detection | Heartbeats with timeouts detect crash failures. | 16 |
| Primary–backup replication | The primary forwards every seat change to the backup before confirming. | 16 |
| Duplicate-retry protection | Each request has a unique `request_id`; repeats are recognised and ignored (RPC lost-reply fix). | 16 |
| Seat hold expiry | Unpaid holds expire after time *T* (RPC client-crash "expiration" fix). | 16 |
| Retry on another server | If a server crashes after receiving a request, the client retries elsewhere; the `request_id` prevents double processing. | 16 |

---

## 5. System Architecture

```mermaid
flowchart LR
    C1[Customer App] -->|REST + WebSocket| D[Dispatcher<br/>Work-pool load balancer]
    A[Admin Dashboard] -->|WebSocket| D
    SIM[Rush Simulator] -->|REST| D
    D --> S1[Booking Server 1]
    D --> S2[Booking Server 2]
    D --> S3[Booking Server 3]
    S1 <-->|mutex / election / heartbeat| S2
    S2 <-->|mutex / election / heartbeat| S3
    S3 <-->|mutex / election / heartbeat| S1
    S1 --- DB1[(SQLite)]
    S2 --- DB2[(SQLite)]
    S3 --- DB3[(SQLite)]
```

- **Dispatcher (port 8000):** receives all customer requests and hands them to the least-busy live server. Pushes live updates to the frontend over WebSocket.
- **Booking servers (ports 8001–8003):** each keeps a Lamport clock, takes part in mutual exclusion and elections, and stores the seat map in its own SQLite file. One acts as **primary**, one as **backup**, and one is elected **coordinator**.
- **Frontend:** a customer booking app and an admin dashboard for the live demo.

---

## 6. Tech Stack

**Principle:** use simple tools and implement the distributed-systems logic ourselves. Ready-made tools like Redis locks, Kubernetes or Nginx would do the mutual exclusion, elections and load balancing for us and leave nothing to demonstrate.

### 6.1 Backend

| Layer | Tool | Purpose |
|---|---|---|
| Language | **Python 3.11+** | Readable by the whole team; strong async support. |
| Booking servers | **FastAPI + Uvicorn** | One FastAPI app per server on its own port. Endpoints: `/request`, `/ok`, `/election`, `/heartbeat`. |
| Server-to-server messages | **httpx (async)** | Mutex, election and heartbeat messages with timeouts (timeouts detect crashes). |
| Dispatcher | **Custom FastAPI app** | Work-pool load balancer written by the team. |
| Storage | **SQLite** (one file per server) | Lightweight seat map; primary writes, backup copies. |
| Background tasks | **asyncio** | Heartbeats, hold expiry, retry timers. |
| Live updates | **FastAPI WebSockets** | `/ws` endpoint sends seat changes, server status and log events. |
| Load simulation | **Locust** (or asyncio + httpx script) | Simulates hundreds of customers booking at once. |
| Logging | **Python `logging` → JSON Lines** | Every event logged with Lamport timestamp, server ID and seat. |
| Analysis | **pandas + matplotlib** | Graphs for results and the report. |

### 6.2 Frontend

| Layer | Tool | Purpose |
|---|---|---|
| Framework | **React 18** | Component-based seat grid and dashboard panels. |
| Build tool | **Vite** | Fast development server and builds. |
| Language | **TypeScript** (or JavaScript) | Catches data-shape mistakes early. |
| Styling | **Tailwind CSS** | Quick styling for seat states and layout. |
| UI components | **shadcn/ui** | Buttons, dialogs, toasts, cards. |
| HTTP client | **Axios** | REST calls to the dispatcher only. |
| Live updates | **WebSockets** | Real-time seat map and server status. |
| Charts | **Recharts** | Load per server, response times. |
| Routing | **React Router** | `/`, `/book/:showId`, `/admin`. |

### 6.3 Tooling

| Tool | Purpose |
|---|---|
| **Git + GitHub** | Version control; one branch per member. |
| **Docker Compose** *(optional)* or `run_all.sh` | Start the whole cluster with one command. |

---

## 7. Frontend Pages

### 7.1 Customer Booking App
- **Movie & showtime list:** choose a show.
- **Seat grid:** 🟩 free · 🟨 held · 🟥 booked · 🟦 your selection. Updates live.
- **Hold timer:** "Your seats are held for 4:59". Seats are released when it runs out.
- **Fake payment → confirmation:** retries reuse the same `request_id`, so the customer is never charged twice.
- **Friendly errors:** "Server busy, retrying on another server…"

### 7.2 Admin Dashboard (for the demo)
- **Server status cards:** alive/crashed, role (Coordinator / Primary / Backup / Worker), current Lamport clock.
- **Load chart:** requests per server over time.
- **Election panel:** the ELECTION message travelling around the ring and the winner.
- **Event log:** live feed ordered by Lamport timestamp, e.g.
  `[ts 42] S2 requested A-14 · [ts 43] S1 OK · [ts 45] S2 BOOKED A-14`
- **Failure buttons:** "Crash S2", "Drop replies on S3", "Start 200-user rush".
- **Results:** double-booking counter (locking off vs on), messages per booking (centralized vs distributed).

---

## 8. Implementation Details

| Component | How it works |
|---|---|
| `LamportClock` | `tick()` before an event or send; `update(ts)` on receive sets clock = max(C, ts) + 1. |
| Centralized mutex | Coordinator keeps a queue per seat; replies OK when free, queues otherwise, sends OK to the next on release. |
| Ricart–Agrawala | Broadcast (seat, server ID, timestamp); enter after OK from all; defer replies when holding or having a lower timestamp. |
| Ring election | Each server knows its successor's port; ELECTION list passed around, dead servers skipped; highest ID wins; COORDINATOR message circulated. |
| Crash detection | Heartbeat every 2 s; a server is marked dead after 3 missed heartbeats. |
| Primary–backup | Primary forwards each seat change to the backup and waits for its acknowledgement before confirming. |
| Duplicate protection | Servers store processed `request_id`s and return the original result for repeats. |
| Hold expiry | Each hold has `expires_at`; a background task frees expired seats. |
| Failure injection | Demo-only endpoints: `/crash` (process exits) and `/drop-replies?on=true`. |

---

## 9. Folder Structure

```
seatlock/
├── frontend/
│   ├── src/
│   │   ├── pages/          # Movies, Booking, Admin
│   │   ├── components/     # SeatGrid, HoldTimer, ServerCard, LoadChart, EventLog, ElectionView
│   │   ├── api/            # axios client + websocket hook
│   │   └── App.tsx
│   └── vite.config.ts
├── dispatcher/             # work-pool load balancer + /ws
├── server/
│   ├── main.py             # FastAPI app
│   ├── lamport.py
│   ├── mutex.py            # centralized + Ricart–Agrawala
│   ├── election.py         # ring algorithm
│   ├── replication.py      # primary–backup
│   └── holds.py            # hold expiry
├── simulator/              # Locust file / rush script
├── analysis/               # notebooks + graphs
├── docker-compose.yml      # optional
└── run_all.sh
```

---

## 10. Demo Plan

| # | Scenario | What the audience sees |
|---|---|---|
| 1 | 200 simulated customers, **locking off** | Double bookings appear on the counter. |
| 2 | Turn **mutual exclusion on** | Zero double bookings; compare centralized vs distributed message counts. |
| 3 | **Overload** one server | Work pool shifts requests to idle servers (load chart). |
| 4 | **Crash the coordinator** | Ring election runs live; booking continues. |
| 5 | **Drop a reply** | Customer retries and is charged only once. |
| 6 | Customer **abandons a hold** | After *T*, seats return to free on everyone's screen. |
| 7 | Review the **event log** | Lamport-ordered history of who got each contested seat and why. |

---

## 11. Expected Results

- Graph: double bookings with and without mutual exclusion.
- Graph: messages per booking, centralized vs Ricart–Agrawala.
- Graph: requests per server, fixed split vs work pool.
- Measurement: time to detect a crash and elect a new coordinator.
- Measurement: bookings lost during a primary crash (target: zero).

---

## 12. Scope

**In scope**
- 3–4 booking servers on one machine or several laptops on the same network.
- Simulated customers and simulated failures (killing processes, dropping replies).
- Fake payment step.

**Out of scope**
- Real payments, user accounts and security.
- Cloud deployment.
- Paxos / Raft (only named in the course; the ring election is used instead).

---

## 13. Team Roles

| Member | Responsibility |
|---|---|
| Person 1 | Seat map and mutual exclusion algorithms (centralized, Ricart–Agrawala, optional token ring). |
| Person 2 | Lamport clocks, logging and ring election. |
| Person 3 | Dispatcher, load balancing and rush simulator. |
| Person 4 | Fault tolerance: heartbeats, primary–backup, duplicate protection, hold expiry; experiments and graphs. |
| Person 5 *(if available)* | Frontend: booking app and admin dashboard. With four members, Person 3 also owns the frontend. |
