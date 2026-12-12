"""Look inside the three servers' SQLite databases (data/server_N.db).

    python check_db.py              # summary per server + replication check
    python check_db.py --recent 10  # also list the 10 newest bookings (from the primary-most copy)
    python check_db.py --show show-1

Opens the files read-only, so it is safe to run while the cluster is up.
"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path

from common import config


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def one(conn: sqlite3.Connection, sql: str, *args) -> int:
    return conn.execute(sql, args).fetchone()[0]


def summary(conn: sqlite3.Connection, show: str | None) -> dict:
    where, args = ("WHERE show_id=?", (show,)) if show else ("", ())
    states = dict(conn.execute(f"SELECT state, COUNT(*) FROM seats {where} GROUP BY state", args).fetchall())
    seq = conn.execute("SELECT value FROM meta WHERE key='last_seq'").fetchone()
    doubles = one(conn, f"SELECT COUNT(*) FROM (SELECT 1 FROM bookings {where} GROUP BY show_id, seat_id HAVING COUNT(*) > 1)", *args)
    return {
        "replica seq": int(seq[0]) if seq else 0,
        "bookings": one(conn, f"SELECT COUNT(*) FROM bookings {where}", *args),
        "payments": one(conn, "SELECT COUNT(*) FROM payments"),
        "revenue": one(conn, "SELECT COALESCE(SUM(amount), 0) FROM payments"),
        "active holds": one(conn, "SELECT COUNT(*) FROM holds WHERE status='active'"),
        "requests seen": one(conn, "SELECT COUNT(*) FROM requests"),
        "seats free": states.get("free", 0),
        "seats held": states.get("held", 0),
        "seats booked": states.get("booked", 0),
        "double-booked": doubles,
    }


def booking_keys(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT booking_id FROM bookings")}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--recent", type=int, default=0, help="list the N newest bookings")
    p.add_argument("--show", help="only count seats/bookings for this show (e.g. show-1)")
    args = p.parse_args()

    dbs = {sid: config.DATA_DIR / f"server_{sid}.db" for sid in sorted(config.SERVERS)}
    conns = {sid: connect(path) for sid, path in dbs.items() if path.exists()}
    for sid, path in dbs.items():
        if sid not in conns:
            print(f"S{sid}: no database yet ({path})")
    if not conns:
        return

    rows = {sid: summary(c, args.show) for sid, c in conns.items()}
    labels = list(next(iter(rows.values())))
    print(f"Databases in {config.DATA_DIR}" + (f"  (show {args.show})" if args.show else ""))
    print(f"{'':16}" + "".join(f"{'S' + str(s):>10}" for s in rows))
    for label in labels:
        print(f"{label:16}" + "".join(f"{rows[s][label]:>10}" for s in rows))

    # Replication check: every copy should hold the same bookings once it has caught up.
    keys = {sid: booking_keys(c) for sid, c in conns.items()}
    union = set().union(*keys.values())
    print()
    if all(k == union for k in keys.values()):
        print(f"Replication OK: all {len(conns)} copies have the same {len(union)} bookings.")
    else:
        for sid, k in keys.items():
            missing = len(union - k)
            note = "up to date" if not missing else f"missing {missing} booking(s) (crashed or still catching up?)"
            print(f"S{sid}: {note}")

    if args.recent:
        best = max(conns, key=lambda s: rows[s]["replica seq"])
        print(f"\nNewest {args.recent} bookings (from S{best}):")
        cur = conns[best].execute(
            "SELECT show_id, seat_id, customer_id, server_id, lamport_ts, created_at "
            "FROM bookings ORDER BY created_at DESC LIMIT ?", (args.recent,))
        for r in cur:
            when = datetime.fromtimestamp(r["created_at"]).strftime("%H:%M:%S")
            print(f"  {when}  {r['show_id']:8} {r['seat_id']:5} {r['customer_id']:<14} via S{r['server_id']}  L={r['lamport_ts']}")


if __name__ == "__main__":
    main()
