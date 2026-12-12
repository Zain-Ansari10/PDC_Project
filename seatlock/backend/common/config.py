"""Cluster-wide configuration shared by the booking servers, dispatcher and simulator.

Everything can be overridden with environment variables so the same code runs on
one laptop (default) or on several laptops on the same network, e.g.

    SEATLOCK_SERVERS="1=http://192.168.1.10:8001,2=http://192.168.1.11:8002,3=http://192.168.1.12:8003"
    SEATLOCK_DISPATCHER_URL="http://192.168.1.10:8000"
"""
from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("SEATLOCK_DATA_DIR", BACKEND_DIR / "data"))
LOG_DIR = Path(os.getenv("SEATLOCK_LOG_DIR", BACKEND_DIR / "logs"))
RESULTS_DIR = Path(os.getenv("SEATLOCK_RESULTS_DIR", BACKEND_DIR / "analysis" / "results"))


def _parse_servers(raw: str | None) -> dict[int, str]:
    if not raw:
        return {
            1: "http://127.0.0.1:8001",
            2: "http://127.0.0.1:8002",
            3: "http://127.0.0.1:8003",
        }
    servers: dict[int, str] = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        sid, url = part.split("=", 1)
        servers[int(sid)] = url.strip().rstrip("/")
    return servers


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


# --- Topology ---------------------------------------------------------------
SERVERS: dict[int, str] = _parse_servers(os.getenv("SEATLOCK_SERVERS"))
DISPATCHER_URL = os.getenv("SEATLOCK_DISPATCHER_URL", "http://127.0.0.1:8000").rstrip("/")
DISPATCHER_HOST = os.getenv("SEATLOCK_DISPATCHER_HOST", "127.0.0.1")
DISPATCHER_PORT = int(os.getenv("SEATLOCK_DISPATCHER_PORT", "8000"))

# --- Crash detection (lecture 16) --------------------------------------------
HEARTBEAT_INTERVAL = _float("SEATLOCK_HEARTBEAT_INTERVAL", 2.0)   # seconds between heartbeats
HEARTBEAT_MISSES = int(os.getenv("SEATLOCK_HEARTBEAT_MISSES", "3"))  # missed beats before "dead"
PEER_TIMEOUT = _float("SEATLOCK_PEER_TIMEOUT", 1.5)               # timeout for one peer message

# --- Booking behaviour -------------------------------------------------------
HOLD_TTL_SECONDS = _float("SEATLOCK_HOLD_TTL", 300.0)   # "Your seats are held for 4:59"
MAX_SEATS_PER_REQUEST = int(os.getenv("SEATLOCK_MAX_SEATS", "6"))
COMMIT_TIMEOUT = _float("SEATLOCK_COMMIT_TIMEOUT", 8.0)  # how long a server keeps retrying the primary
LOCK_LEASE_SECONDS = _float("SEATLOCK_LOCK_LEASE", 20.0) # coordinator frees locks held longer than this
DROP_REPLY_DELAY = _float("SEATLOCK_DROP_REPLY_DELAY", 30.0)  # "lost reply" = never answer in time

# --- Dispatcher --------------------------------------------------------------
SLOTS_PER_SERVER = int(os.getenv("SEATLOCK_SLOTS_PER_SERVER", "4"))  # concurrent requests per server
ATTEMPT_TIMEOUT = _float("SEATLOCK_ATTEMPT_TIMEOUT", 10.0)  # dispatcher -> server timeout per attempt
MAX_ATTEMPTS = int(os.getenv("SEATLOCK_MAX_ATTEMPTS", "3"))   # try up to this many servers
QUEUE_TIMEOUT = _float("SEATLOCK_QUEUE_TIMEOUT", 45.0)       # give up on a queued job after this

# Runtime settings every booking server starts with. The dispatcher pushes the
# cluster-wide values to all servers (POST /config) so they always agree.
DEFAULT_SETTINGS: dict = {
    "mutex_mode": "centralized",   # "none" | "centralized" | "ricart_agrawala"
    "ordered_locking": True,       # acquire seat locks in sorted order (prevents deadlock)
    "process_delay_ms": 20,        # artificial gap between "check seat" and "write seat" (race window)
    "hold_ttl": HOLD_TTL_SECONDS,
    "lock_timeout": 10.0,          # give up acquiring locks after this (deadlock detection)
}

MUTEX_MODES = ("none", "centralized", "ricart_agrawala")


def server_port(server_id: int) -> int:
    url = SERVERS[server_id]
    return int(url.rsplit(":", 1)[1].split("/")[0])


def server_host(server_id: int) -> str:
    url = SERVERS[server_id]
    host = url.split("://", 1)[-1].rsplit(":", 1)[0]
    return host
