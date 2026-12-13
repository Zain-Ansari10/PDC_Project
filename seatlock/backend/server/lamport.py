"""Lamport logical clock (lecture 10).

Rules:
  * tick()      -- before every local event or message send:  C = C + 1
  * update(ts)  -- on receiving a message stamped ts:          C = max(C, ts) + 1

Conflicts on the same seat are resolved by comparing (timestamp, server_id) pairs:
the smaller timestamp wins and the server ID breaks ties, giving a total order.

Every change is also kept in a short trace (before -> after, and the received timestamp
for a receive) so the dashboard can show the rules being applied as a table.
"""
from __future__ import annotations

import collections
import re
import threading
import time
from typing import Any

TRACE_SIZE = 4000
SEAT_ID = re.compile(r"^[A-Za-z]-\d+$")


class LamportClock:
    def __init__(self, start: int = 0) -> None:
        self._time = start
        self._lock = threading.Lock()
        self._seq = 0
        self.trace: collections.deque[dict] = collections.deque(maxlen=TRACE_SIZE)

    @property
    def time(self) -> int:
        return self._time

    def _record(self, op: str, before: int, after: int, received: int | None,
                note: str | None, meta: dict[str, Any]) -> None:
        self._seq += 1
        entry = {"seq": self._seq, "op": op, "before": before, "after": after, "received": received,
                 "note": note, "wall": round(time.time(), 4)}
        entry.update({k: v for k, v in meta.items() if v is not None})
        self.trace.append(entry)

    def tick(self, note: str | None = None, *, op: str = "local", **meta: Any) -> int:
        with self._lock:
            before = self._time
            self._time += 1
            self._record(op, before, self._time, None, note, meta)
            return self._time

    def update(self, received: int | None, note: str | None = None, **meta: Any) -> int:
        with self._lock:
            before = self._time
            self._time = max(self._time, int(received or 0)) + 1
            self._record("receive", before, self._time, int(received or 0), note, meta)
            return self._time

    def label(self, ts: int, note: str, *, op: str | None = None, **meta: Any) -> None:
        """Name an earlier, still unnamed tick that produced `ts` (callers often tick first, log later)."""
        with self._lock:
            for i, entry in enumerate(reversed(self.trace)):
                if i >= 200:
                    return
                if entry["after"] == ts and entry["op"] != "receive":
                    if entry["note"] is None:
                        entry["note"] = note
                        if op:
                            entry["op"] = op
                        entry.update({k: v for k, v in meta.items() if v is not None})
                    return

    def recent(self, limit: int, q: str | None = None) -> list[dict]:
        with self._lock:
            entries = list(self.trace)
        if q:
            # A seat ID ("A-1") must match whole, so it does not also match A-10..A-14.
            pattern = re.compile(rf"(?<![\w-]){re.escape(q)}(?![\w-])" if SEAT_ID.match(q) else re.escape(q), re.I)
            entries = [e for e in entries if pattern.search(e.get("note") or "") or pattern.fullmatch(str(e.get("seat") or ""))]
        return entries[-limit:]


def happened_before(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Total order on (lamport_ts, server_id) pairs used to break seat conflicts."""
    return a < b
