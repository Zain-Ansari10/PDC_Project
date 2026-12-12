"""Lamport logical clock (lecture 10).

Rules:
  * tick()      -- before every local event or message send:  C = C + 1
  * update(ts)  -- on receiving a message stamped ts:          C = max(C, ts) + 1

Conflicts on the same seat are resolved by comparing (timestamp, server_id) pairs:
the smaller timestamp wins and the server ID breaks ties, giving a total order.
"""
from __future__ import annotations

import threading


class LamportClock:
    def __init__(self, start: int = 0) -> None:
        self._time = start
        self._lock = threading.Lock()

    @property
    def time(self) -> int:
        return self._time

    def tick(self) -> int:
        with self._lock:
            self._time += 1
            return self._time

    def update(self, received: int | None) -> int:
        with self._lock:
            self._time = max(self._time, int(received or 0)) + 1
            return self._time


def happened_before(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Total order on (lamport_ts, server_id) pairs used to break seat conflicts."""
    return a < b
