"""SQLite seat map (one file per server).

The primary applies every change; the backup and the other servers apply the same
batches of operations ("ops") in the same order, so all copies converge.

Ops are plain dicts so they can be sent over HTTP unchanged:
    {"op": "set_seat", ...}          seat -> free/held/booked
    {"op": "free_seat_if_hold", ...} seat -> free, only if still held by that hold
    {"op": "insert_hold", ...}
    {"op": "cas_hold", ...}          hold status compare-and-set (pay vs expiry race)
    {"op": "insert_booking", ...}
    {"op": "insert_payment", ...}
    {"op": "record_request", ...}    remember request_id -> result (duplicate protection)
    {"op": "reset"}                  wipe and reseed (demo only)

`authoritative=True` (on the primary) evaluates the checks in cas_hold/record_request and
aborts the whole batch if one fails. Replicas apply the batch as given.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

ROWS = "ABCDEFGHIJ"
SEATS_PER_ROW = 14
PREMIUM_ROWS = "IJ"
PREMIUM_MULTIPLIER = 1.5

# (show_id, movie, starts_at, hall, base_price)
SHOWS = [
    ("show-1", "The Last Lantern", "2026-12-18 18:00", "Hall 1", 900),
    ("show-2", "Orbit of Ash", "2026-12-18 21:30", "Hall 2", 1100),
    ("show-3", "Paper Tigers", "2026-12-19 15:00", "Hall 1", 750),
]

TABLES = ["shows", "seats", "holds", "bookings", "payments", "requests", "meta"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS shows (
    show_id TEXT PRIMARY KEY, movie TEXT, starts_at TEXT, hall TEXT, price INTEGER
);
CREATE TABLE IF NOT EXISTS seats (
    show_id TEXT, seat_id TEXT, row_label TEXT, number INTEGER, section TEXT,
    state TEXT NOT NULL DEFAULT 'free', customer_id TEXT, hold_id TEXT,
    updated_ts INTEGER DEFAULT 0, updated_by INTEGER,
    PRIMARY KEY (show_id, seat_id)
);
CREATE TABLE IF NOT EXISTS holds (
    hold_id TEXT PRIMARY KEY, request_id TEXT, show_id TEXT, customer_id TEXT,
    seats TEXT, status TEXT, amount INTEGER, created_at REAL, expires_at REAL, server_id INTEGER
);
CREATE TABLE IF NOT EXISTS bookings (
    booking_id TEXT PRIMARY KEY, request_id TEXT, hold_id TEXT, show_id TEXT, seat_id TEXT,
    customer_id TEXT, lamport_ts INTEGER, server_id INTEGER, created_at REAL
);
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY, request_id TEXT UNIQUE, hold_id TEXT, customer_id TEXT,
    amount INTEGER, created_at REAL
);
CREATE TABLE IF NOT EXISTS requests (
    request_id TEXT PRIMARY KEY, kind TEXT, result TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS idx_holds_status ON holds(status, expires_at);
CREATE INDEX IF NOT EXISTS idx_bookings_seat ON bookings(show_id, seat_id);
"""


class CasFailed(Exception):
    """A compare-and-set on a hold failed (already paid / expired / cancelled)."""


class DuplicateRequest(Exception):
    """The request_id was already processed; carries the original result."""

    def __init__(self, result: dict) -> None:
        super().__init__("duplicate request")
        self.result = result


def all_seat_ids() -> list[str]:
    return [f"{r}-{n}" for r in ROWS for n in range(1, SEATS_PER_ROW + 1)]


ALL_SEATS = set(all_seat_ids())


def seat_sort_key(seat_id: str) -> tuple[str, int]:
    row, num = seat_id.split("-")
    return row, int(num)


class SeatStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        if self.conn.execute("SELECT COUNT(*) FROM shows").fetchone()[0] == 0:
            self.conn.execute("BEGIN IMMEDIATE")
            self._seed()
            self.conn.execute("COMMIT")

    # ------------------------------------------------------------------ setup
    def _seed(self) -> None:
        c = self.conn
        for show_id, movie, starts_at, hall, price in SHOWS:
            c.execute("INSERT INTO shows VALUES (?,?,?,?,?)", (show_id, movie, starts_at, hall, price))
            for r in ROWS:
                section = "premium" if r in PREMIUM_ROWS else "standard"
                for n in range(1, SEATS_PER_ROW + 1):
                    c.execute(
                        "INSERT INTO seats (show_id, seat_id, row_label, number, section) VALUES (?,?,?,?,?)",
                        (show_id, f"{r}-{n}", r, n, section),
                    )

    # ------------------------------------------------------------------ writes
    def apply(self, ops: list[dict], *, authoritative: bool, seq: int | None = None) -> list[dict]:
        """Apply a batch atomically. Returns the seat changes (for live updates)."""
        changed: list[dict] = []
        c = self.conn
        c.execute("BEGIN IMMEDIATE")
        try:
            for op in ops:
                self._apply_one(op, authoritative, changed)
            if seq is not None:
                c.execute("INSERT OR REPLACE INTO meta VALUES ('last_seq', ?)", (str(seq),))
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
        return changed

    def _apply_one(self, op: dict, authoritative: bool, changed: list[dict]) -> None:
        c = self.conn
        kind = op["op"]
        if kind == "record_request":
            if authoritative:
                row = c.execute("SELECT result FROM requests WHERE request_id=?", (op["request_id"],)).fetchone()
                if row:
                    raise DuplicateRequest(json.loads(row["result"]))
            c.execute("INSERT OR REPLACE INTO requests VALUES (?,?,?,?)",
                      (op["request_id"], op.get("kind"), json.dumps(op["result"]), op.get("created_at", time.time())))
        elif kind == "set_seat":
            c.execute(
                "UPDATE seats SET state=?, customer_id=?, hold_id=?, updated_ts=?, updated_by=? "
                "WHERE show_id=? AND seat_id=?",
                (op["state"], op.get("customer_id"), op.get("hold_id"), op.get("ts", 0), op.get("server_id"),
                 op["show_id"], op["seat_id"]),
            )
            changed.append({"show_id": op["show_id"], "seat_id": op["seat_id"], "state": op["state"],
                            "customer_id": op.get("customer_id"), "hold_id": op.get("hold_id")})
        elif kind == "free_seat_if_hold":
            cur = c.execute(
                "UPDATE seats SET state='free', customer_id=NULL, hold_id=NULL, updated_ts=?, updated_by=? "
                "WHERE show_id=? AND seat_id=? AND hold_id=? AND state='held'",
                (op.get("ts", 0), op.get("server_id"), op["show_id"], op["seat_id"], op["hold_id"]),
            )
            if cur.rowcount:
                changed.append({"show_id": op["show_id"], "seat_id": op["seat_id"], "state": "free",
                                "customer_id": None, "hold_id": None})
        elif kind == "insert_hold":
            c.execute(
                "INSERT OR REPLACE INTO holds VALUES (?,?,?,?,?,?,?,?,?,?)",
                (op["hold_id"], op.get("request_id"), op["show_id"], op["customer_id"], json.dumps(op["seats"]),
                 op.get("status", "active"), op.get("amount", 0), op["created_at"], op["expires_at"],
                 op.get("server_id")),
            )
        elif kind == "cas_hold":
            if authoritative:
                row = c.execute("SELECT status, expires_at FROM holds WHERE hold_id=?", (op["hold_id"],)).fetchone()
                if row is None:
                    raise CasFailed("hold not found")
                if row["status"] != op["expect"]:
                    raise CasFailed(f"hold is {row['status']}")
                if op.get("require_unexpired") and row["expires_at"] <= time.time():
                    raise CasFailed("hold expired")
            c.execute("UPDATE holds SET status=? WHERE hold_id=?", (op["new"], op["hold_id"]))
        elif kind == "insert_booking":
            c.execute(
                "INSERT OR REPLACE INTO bookings VALUES (?,?,?,?,?,?,?,?,?)",
                (op["booking_id"], op.get("request_id"), op.get("hold_id"), op["show_id"], op["seat_id"],
                 op["customer_id"], op.get("lamport_ts", 0), op.get("server_id"), op.get("created_at", time.time())),
            )
        elif kind == "insert_payment":
            c.execute(
                "INSERT OR IGNORE INTO payments VALUES (?,?,?,?,?,?)",
                (op["payment_id"], op["request_id"], op.get("hold_id"), op["customer_id"], op["amount"],
                 op.get("created_at", time.time())),
            )
        elif kind == "reset":
            for t in ("shows", "seats", "holds", "bookings", "payments", "requests"):
                c.execute(f"DELETE FROM {t}")
            self._seed()
            changed.append({"show_id": "*", "seat_id": "*", "state": "reset"})
        else:
            raise ValueError(f"unknown op {kind!r}")

    # ------------------------------------------------------------------ replication helpers
    def last_seq(self) -> int:
        row = self.conn.execute("SELECT value FROM meta WHERE key='last_seq'").fetchone()
        return int(row["value"]) if row else 0

    def snapshot(self) -> dict:
        tables = {}
        for t in TABLES:
            cur = self.conn.execute(f"SELECT * FROM {t}")
            cols = [d[0] for d in cur.description]
            tables[t] = {"columns": cols, "rows": [list(r) for r in cur.fetchall()]}
        return {"last_seq": self.last_seq(), "tables": tables}

    def load_snapshot(self, snap: dict) -> None:
        c = self.conn
        c.execute("BEGIN IMMEDIATE")
        try:
            for t in TABLES:
                c.execute(f"DELETE FROM {t}")
                data = snap["tables"].get(t)
                if not data or not data["rows"]:
                    continue
                cols = ",".join(data["columns"])
                marks = ",".join("?" * len(data["columns"]))
                c.executemany(f"INSERT INTO {t} ({cols}) VALUES ({marks})", data["rows"])
            c.execute("INSERT OR REPLACE INTO meta VALUES ('last_seq', ?)", (str(snap["last_seq"]),))
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------ reads
    def list_shows(self) -> list[dict]:
        rows = self.conn.execute(
            """SELECT s.*,
                      SUM(CASE WHEN st.state='free' THEN 1 ELSE 0 END) AS free,
                      SUM(CASE WHEN st.state='held' THEN 1 ELSE 0 END) AS held,
                      SUM(CASE WHEN st.state='booked' THEN 1 ELSE 0 END) AS booked,
                      COUNT(st.seat_id) AS total
               FROM shows s LEFT JOIN seats st ON st.show_id = s.show_id
               GROUP BY s.show_id ORDER BY s.starts_at"""
        ).fetchall()
        return [dict(r) for r in rows]

    def get_show(self, show_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM shows WHERE show_id=?", (show_id,)).fetchone()
        return dict(row) if row else None

    def list_seats(self, show_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT seat_id, row_label, number, section, state, customer_id, hold_id, updated_ts, updated_by "
            "FROM seats WHERE show_id=? ORDER BY row_label, number",
            (show_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def seat_states(self, show_id: str, seat_ids: list[str]) -> dict[str, dict]:
        marks = ",".join("?" * len(seat_ids))
        rows = self.conn.execute(
            f"SELECT seat_id, state, customer_id, hold_id FROM seats WHERE show_id=? AND seat_id IN ({marks})",
            (show_id, *seat_ids),
        ).fetchall()
        return {r["seat_id"]: dict(r) for r in rows}

    def price_for(self, show_id: str, seat_ids: list[str]) -> int:
        show = self.get_show(show_id)
        if not show:
            return 0
        total = 0.0
        for s in seat_ids:
            total += show["price"] * (PREMIUM_MULTIPLIER if s.split("-")[0] in PREMIUM_ROWS else 1)
        return int(round(total))

    def get_hold(self, hold_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM holds WHERE hold_id=?", (hold_id,)).fetchone()
        if not row:
            return None
        hold = dict(row)
        hold["seats"] = json.loads(hold["seats"])
        return hold

    def get_request(self, request_id: str) -> dict | None:
        row = self.conn.execute("SELECT result FROM requests WHERE request_id=?", (request_id,)).fetchone()
        return json.loads(row["result"]) if row else None

    def expired_holds(self, now: float) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM holds WHERE status='active' AND expires_at <= ?", (now,)
        ).fetchall()
        out = []
        for r in rows:
            h = dict(r)
            h["seats"] = json.loads(h["seats"])
            out.append(h)
        return out

    def all_bookings(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM bookings ORDER BY lamport_ts").fetchall()
        return [dict(r) for r in rows]

    def customer_bookings(self, customer_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM bookings WHERE customer_id=? ORDER BY created_at", (customer_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict[str, Any]:
        c = self.conn
        doubles = c.execute(
            "SELECT show_id, seat_id, COUNT(*) AS n, GROUP_CONCAT(customer_id) AS customers "
            "FROM bookings GROUP BY show_id, seat_id HAVING n > 1"
        ).fetchall()
        dup_charges = c.execute(
            "SELECT COUNT(*) FROM (SELECT hold_id FROM payments WHERE hold_id IS NOT NULL "
            "GROUP BY hold_id HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        states = {r["state"]: r["n"] for r in c.execute("SELECT state, COUNT(*) AS n FROM seats GROUP BY state")}
        return {
            "total_bookings": c.execute("SELECT COUNT(*) FROM bookings").fetchone()[0],
            "total_payments": c.execute("SELECT COUNT(*) FROM payments").fetchone()[0],
            "revenue": c.execute("SELECT COALESCE(SUM(amount),0) FROM payments").fetchone()[0],
            "active_holds": c.execute("SELECT COUNT(*) FROM holds WHERE status='active'").fetchone()[0],
            "expired_holds": c.execute("SELECT COUNT(*) FROM holds WHERE status='expired'").fetchone()[0],
            "double_booked_seats": len(doubles),
            "extra_bookings": sum(r["n"] - 1 for r in doubles),
            "double_booked": [dict(r) for r in doubles][:50],
            "duplicate_charges": dup_charges,
            "seat_states": states,
            "processed_requests": c.execute("SELECT COUNT(*) FROM requests").fetchone()[0],
            "last_seq": self.last_seq(),
        }
