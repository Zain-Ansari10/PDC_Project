"""Customer-facing booking logic: hold -> fake payment -> confirmation.

Flow for a hold (or a direct "book") on any server:
  1. Duplicate check: ask the primary whether this request_id was already processed.
     If so, return the original result -- a retried request is never processed twice.
  2. Lock the seats (mutex mode: none / centralized / Ricart-Agrawala).
  3. Read the seats' state from the primary; reject if any is not free.
  4. (process_delay_ms: the gap between "check" and "write" where races happen.)
  5. Commit the change through the primary, which replicates to the backup.
  6. Release the locks.

Without locking, two servers can both pass step 3 for the same seat and both commit --
that is the double booking the demo shows. With locking, step 3 + 5 are a critical section.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import TYPE_CHECKING

from common import config

from .mutex import LockTimeout
from .storage import ALL_SEATS, seat_sort_key

if TYPE_CHECKING:
    from .node import Node


def _fail(error: str, message: str, **extra) -> dict:
    return {"ok": False, "error": error, "message": message, **extra}


class BookingService:
    def __init__(self, node: "Node") -> None:
        self.node = node

    # ------------------------------------------------------------------ helpers
    def _validate(self, show_id: str, seats: list[str]) -> tuple[list[str], dict | None]:
        if self.node.storage.get_show(show_id) is None:
            return [], _fail("unknown_show", f"Show {show_id} does not exist")
        clean = list(dict.fromkeys(s.strip().upper() for s in seats if s and s.strip()))
        if not clean:
            return [], _fail("no_seats", "Select at least one seat")
        if len(clean) > config.MAX_SEATS_PER_REQUEST:
            return [], _fail("too_many_seats", f"At most {config.MAX_SEATS_PER_REQUEST} seats per booking")
        bad = [s for s in clean if s not in ALL_SEATS]
        if bad:
            return [], _fail("unknown_seat", f"Unknown seats: {', '.join(bad)}")
        return clean, None

    async def _check_duplicate(self, request_id: str, kind: str) -> dict | None:
        prev = await self.node.replication.lookup_request(request_id)
        if prev is None:
            return None
        self.node.counters["duplicates"] += 1
        self.node.events.log("DUPLICATE", f"S{self.node.id} recognised retried {kind} {request_id[:8]}: "
                                          f"returning original result", request_id=request_id, kind=kind)
        return {**prev, "duplicate": True}

    async def _race_window(self) -> None:
        delay = float(self.node.settings.get("process_delay_ms", 0))
        if delay > 0:
            await asyncio.sleep(delay / 1000.0)

    # ------------------------------------------------------------------ hold / book
    async def hold(self, request_id: str, customer_id: str, show_id: str, seats: list[str]) -> dict:
        return await self._reserve(request_id, customer_id, show_id, seats, direct_book=False)

    async def book(self, request_id: str, customer_id: str, show_id: str, seats: list[str]) -> dict:
        """Hold + pay in one step (used by the rush simulator)."""
        return await self._reserve(request_id, customer_id, show_id, seats, direct_book=True)

    async def _reserve(self, request_id: str, customer_id: str, show_id: str, seats: list[str],
                       direct_book: bool) -> dict:
        kind = "book" if direct_book else "hold"
        seats, err = self._validate(show_id, seats)
        if err:
            return err
        ts = self.node.clock.tick()
        self.node.events.log("REQUEST", f"S{self.node.id} got {kind} {', '.join(seats)} for {customer_id}",
                             ts=ts, show_id=show_id, seat=",".join(seats), customer_id=customer_id,
                             request_id=request_id, kind=kind)
        dup = await self._check_duplicate(request_id, kind)
        if dup:
            return dup
        try:
            async with self.node.mutex.locked(show_id, seats):
                states = await self.node.replication.read_seats(show_id, seats)
                taken = [s for s in seats if states.get(s, {}).get("state") != "free"]
                if taken:
                    self.node.events.log("REJECTED", f"S{self.node.id} rejected {', '.join(taken)} for "
                                                     f"{customer_id}: already taken",
                                         show_id=show_id, seat=",".join(taken), customer_id=customer_id)
                    return _fail("seat_unavailable", f"Seat(s) {', '.join(taken)} already taken", seats=taken)

                await self._race_window()
                result, ops = self._build_reserve(request_id, customer_id, show_id, seats, direct_book)
                commit = await self.node.replication.commit(ops)
        except LockTimeout as e:
            return _fail("lock_timeout", f"Could not lock seat {e.resource.split(':')[1]} in time "
                                         f"(possible deadlock); please retry", holding=e.held)

        if commit["status"] == "duplicate":
            self.node.counters["duplicates"] += 1
            return {**commit["result"], "duplicate": True}
        if commit["status"] != "ok":
            return _fail("conflict", commit.get("reason", "commit failed"))

        event = "BOOKED" if direct_book else "HELD"
        for s in seats:
            self.node.events.log(event, f"S{self.node.id} {event.lower()} {s} for {customer_id}",
                                 show_id=show_id, seat=s, customer_id=customer_id, request_id=request_id)
        self.node.counters["bookings" if direct_book else "holds"] += 1
        return result

    def _build_reserve(self, request_id: str, customer_id: str, show_id: str, seats: list[str],
                       direct_book: bool) -> tuple[dict, list[dict]]:
        node = self.node
        now = time.time()
        ts = node.clock.tick()
        amount = node.storage.price_for(show_id, seats)
        seats_sorted = sorted(seats, key=seat_sort_key)
        hold_id = f"H-{uuid.uuid4().hex[:12]}"
        ops: list[dict] = []
        if direct_book:
            booking_ids = [f"B-{uuid.uuid4().hex[:12]}" for _ in seats_sorted]
            payment_id = f"P-{uuid.uuid4().hex[:12]}"
            result = {"ok": True, "status": "booked", "request_id": request_id, "customer_id": customer_id,
                      "show_id": show_id, "seats": seats_sorted, "booking_ids": booking_ids,
                      "payment_id": payment_id, "amount": amount, "lamport_ts": ts, "booked_by": node.id}
            for s, bid in zip(seats_sorted, booking_ids):
                ops.append({"op": "set_seat", "show_id": show_id, "seat_id": s, "state": "booked",
                            "customer_id": customer_id, "hold_id": None, "ts": ts, "server_id": node.id})
                ops.append({"op": "insert_booking", "booking_id": bid, "request_id": request_id, "hold_id": None,
                            "show_id": show_id, "seat_id": s, "customer_id": customer_id, "lamport_ts": ts,
                            "server_id": node.id, "created_at": now})
            ops.append({"op": "insert_payment", "payment_id": payment_id, "request_id": request_id,
                        "hold_id": None, "customer_id": customer_id, "amount": amount, "created_at": now})
        else:
            ttl = float(node.settings["hold_ttl"])
            result = {"ok": True, "status": "held", "request_id": request_id, "customer_id": customer_id,
                      "show_id": show_id, "seats": seats_sorted, "hold_id": hold_id, "amount": amount,
                      "expires_at": now + ttl, "hold_ttl": ttl, "lamport_ts": ts, "held_by": node.id}
            ops.append({"op": "insert_hold", "hold_id": hold_id, "request_id": request_id, "show_id": show_id,
                        "customer_id": customer_id, "seats": seats_sorted, "status": "active", "amount": amount,
                        "created_at": now, "expires_at": now + ttl, "server_id": node.id})
            for s in seats_sorted:
                ops.append({"op": "set_seat", "show_id": show_id, "seat_id": s, "state": "held",
                            "customer_id": customer_id, "hold_id": hold_id, "ts": ts, "server_id": node.id})
        ops.append({"op": "record_request", "request_id": request_id, "kind": "book" if direct_book else "hold",
                    "result": result, "created_at": now})
        return result, ops

    # ------------------------------------------------------------------ pay
    async def pay(self, request_id: str, customer_id: str, hold_id: str) -> dict:
        node = self.node
        node.events.log("REQUEST", f"S{node.id} got payment for hold {hold_id} from {customer_id}",
                        customer_id=customer_id, request_id=request_id, kind="pay", hold_id=hold_id)
        dup = await self._check_duplicate(request_id, "pay")
        if dup:
            return dup
        hold = await node.replication.read_hold(hold_id)
        if hold is None:
            return _fail("hold_not_found", "This hold does not exist")
        if hold["customer_id"] != customer_id:
            return _fail("not_your_hold", "This hold belongs to another customer")
        if hold["status"] == "paid":
            return _fail("already_paid", "This hold was already paid (you were charged once)")
        if hold["status"] != "active" or hold["expires_at"] <= time.time():
            return _fail("hold_expired", "Your hold expired and the seats were released")

        now = time.time()
        ts = node.clock.tick()
        booking_ids = [f"B-{uuid.uuid4().hex[:12]}" for _ in hold["seats"]]
        payment_id = f"P-{uuid.uuid4().hex[:12]}"
        result = {"ok": True, "status": "booked", "request_id": request_id, "customer_id": customer_id,
                  "show_id": hold["show_id"], "seats": hold["seats"], "hold_id": hold_id,
                  "booking_ids": booking_ids, "payment_id": payment_id, "amount": hold["amount"],
                  "lamport_ts": ts, "booked_by": node.id}
        ops: list[dict] = [{"op": "cas_hold", "hold_id": hold_id, "expect": "active", "new": "paid",
                            "require_unexpired": True}]
        for s, bid in zip(hold["seats"], booking_ids):
            ops.append({"op": "set_seat", "show_id": hold["show_id"], "seat_id": s, "state": "booked",
                        "customer_id": customer_id, "hold_id": hold_id, "ts": ts, "server_id": node.id})
            ops.append({"op": "insert_booking", "booking_id": bid, "request_id": request_id, "hold_id": hold_id,
                        "show_id": hold["show_id"], "seat_id": s, "customer_id": customer_id, "lamport_ts": ts,
                        "server_id": node.id, "created_at": now})
        ops.append({"op": "insert_payment", "payment_id": payment_id, "request_id": request_id, "hold_id": hold_id,
                    "customer_id": customer_id, "amount": hold["amount"], "created_at": now})
        ops.append({"op": "record_request", "request_id": request_id, "kind": "pay", "result": result,
                    "created_at": now})

        commit = await node.replication.commit(ops)
        if commit["status"] == "duplicate":
            node.counters["duplicates"] += 1
            return {**commit["result"], "duplicate": True}
        if commit["status"] == "cas_failed":
            return _fail("hold_expired", f"Payment refused: {commit.get('reason')}")
        if commit["status"] != "ok":
            return _fail("conflict", commit.get("reason", "commit failed"))
        node.counters["payments"] += 1
        for s in hold["seats"]:
            node.events.log("BOOKED", f"S{node.id} BOOKED {s} for {customer_id} (paid {hold['amount']})",
                            show_id=hold["show_id"], seat=s, customer_id=customer_id, request_id=request_id)
        return result

    # ------------------------------------------------------------------ cancel
    async def cancel(self, request_id: str, customer_id: str, hold_id: str) -> dict:
        node = self.node
        dup = await self._check_duplicate(request_id, "cancel")
        if dup:
            return dup
        hold = await node.replication.read_hold(hold_id)
        if hold is None:
            return _fail("hold_not_found", "This hold does not exist")
        if hold["customer_id"] != customer_id:
            return _fail("not_your_hold", "This hold belongs to another customer")
        ts = node.clock.tick()
        result = {"ok": True, "status": "cancelled", "request_id": request_id, "hold_id": hold_id,
                  "seats": hold["seats"], "show_id": hold["show_id"]}
        ops: list[dict] = [{"op": "cas_hold", "hold_id": hold_id, "expect": "active", "new": "cancelled"}]
        ops += [{"op": "free_seat_if_hold", "show_id": hold["show_id"], "seat_id": s, "hold_id": hold_id,
                 "ts": ts, "server_id": node.id} for s in hold["seats"]]
        ops.append({"op": "record_request", "request_id": request_id, "kind": "cancel", "result": result})
        commit = await node.replication.commit(ops)
        if commit["status"] == "duplicate":
            return {**commit["result"], "duplicate": True}
        if commit["status"] != "ok":
            return _fail("cannot_cancel", f"Cannot cancel: {commit.get('reason')}")
        node.events.log("CANCELLED", f"{customer_id} released {', '.join(hold['seats'])}",
                        show_id=hold["show_id"], seat=",".join(hold["seats"]), hold_id=hold_id)
        return result
