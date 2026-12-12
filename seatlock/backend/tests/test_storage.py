import time

import pytest

from server.storage import CasFailed, DuplicateRequest, SeatStore


@pytest.fixture
def store(tmp_path):
    return SeatStore(tmp_path / "s.db")


def _hold_ops(hold_id="H-1", seat="A-1", request_id="r1", ttl=60):
    now = time.time()
    return [
        {"op": "insert_hold", "hold_id": hold_id, "request_id": request_id, "show_id": "show-1",
         "customer_id": "alice", "seats": [seat], "created_at": now, "expires_at": now + ttl},
        {"op": "set_seat", "show_id": "show-1", "seat_id": seat, "state": "held", "customer_id": "alice",
         "hold_id": hold_id},
        {"op": "record_request", "request_id": request_id, "result": {"ok": True, "hold_id": hold_id}},
    ]


def test_seeded(store):
    shows = store.list_shows()
    assert len(shows) == 3
    assert all(s["free"] == s["total"] for s in shows)


def test_duplicate_request_returns_original(store):
    store.apply(_hold_ops(), authoritative=True, seq=1)
    with pytest.raises(DuplicateRequest) as e:
        store.apply(_hold_ops(hold_id="H-2", seat="A-2"), authoritative=True, seq=2)
    assert e.value.result["hold_id"] == "H-1"
    # the whole second batch was rolled back
    assert store.seat_states("show-1", ["A-2"])["A-2"]["state"] == "free"
    assert store.last_seq() == 1


def test_cas_hold_pay_vs_expiry(store):
    store.apply(_hold_ops(), authoritative=True)
    store.apply([{"op": "cas_hold", "hold_id": "H-1", "expect": "active", "new": "paid"}], authoritative=True)
    with pytest.raises(CasFailed):
        store.apply([{"op": "cas_hold", "hold_id": "H-1", "expect": "active", "new": "expired"}], authoritative=True)


def test_expired_hold_frees_seat_only_if_still_held(store):
    store.apply(_hold_ops(ttl=-1), authoritative=True)
    assert [h["hold_id"] for h in store.expired_holds(time.time())] == ["H-1"]
    store.apply([{"op": "free_seat_if_hold", "show_id": "show-1", "seat_id": "A-1", "hold_id": "H-1"}],
                authoritative=True)
    assert store.seat_states("show-1", ["A-1"])["A-1"]["state"] == "free"


def test_double_booking_is_detected(store):
    for i, cust in enumerate(["alice", "bob"]):
        store.apply([{"op": "insert_booking", "booking_id": f"B-{i}", "show_id": "show-1", "seat_id": "A-1",
                      "customer_id": cust}], authoritative=True)
    stats = store.stats()
    assert stats["double_booked_seats"] == 1
    assert stats["extra_bookings"] == 1


def test_snapshot_roundtrip(store, tmp_path):
    store.apply(_hold_ops(), authoritative=True, seq=7)
    replica = SeatStore(tmp_path / "replica.db")
    replica.load_snapshot(store.snapshot())
    assert replica.last_seq() == 7
    assert replica.seat_states("show-1", ["A-1"])["A-1"]["state"] == "held"
    assert replica.get_request("r1")["hold_id"] == "H-1"
