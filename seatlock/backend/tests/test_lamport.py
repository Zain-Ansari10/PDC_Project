from server.lamport import LamportClock, happened_before


def test_tick_increments():
    c = LamportClock()
    assert c.tick() == 1
    assert c.tick() == 2


def test_update_takes_max_plus_one():
    c = LamportClock()
    c.tick()                      # 1
    assert c.update(10) == 11     # max(1, 10) + 1
    assert c.update(3) == 12      # max(11, 3) + 1


def test_ties_broken_by_server_id():
    assert happened_before((5, 1), (5, 2))
    assert happened_before((4, 3), (5, 1))
    assert not happened_before((5, 2), (5, 1))


def test_trace_records_the_rule_applied():
    c = LamportClock()
    c.tick("booked A-1")                                  # local: 0 -> 1
    c.tick(op="send", peer=2, kind="REQUEST")             # send:  1 -> 2
    c.update(10, "received OK from S2", peer=2)           # receive: max(2, 10) + 1 = 11
    c.update(3, "received late message", peer=3)          # receive: max(11, 3) + 1 = 12
    t = list(c.trace)
    assert [(e["op"], e["before"], e["after"]) for e in t] == [
        ("local", 0, 1), ("send", 1, 2), ("receive", 2, 11), ("receive", 11, 12)]
    assert t[2]["received"] == 10 and t[2]["peer"] == 2
    assert t[0]["received"] is None


def test_label_names_an_earlier_tick_once():
    c = LamportClock()
    ts = c.tick()
    c.label(ts, "MUTEX_REQUEST A-5", op="send", seat="A-5")
    c.label(ts, "second label is ignored")
    e = c.trace[-1]
    assert (e["note"], e["op"], e["seat"]) == ("MUTEX_REQUEST A-5", "send", "A-5")


def test_recent_filters_by_seat_or_text():
    c = LamportClock()
    c.tick("sent REQUEST A-5 to S2", seat="A-5")
    c.tick("sent ELECTION to S3")
    assert [e["after"] for e in c.recent(10, "a-5")] == [1]
    assert [e["after"] for e in c.recent(10, "election")] == [2]
    assert len(c.recent(1)) == 1


def test_seat_filter_matches_whole_seat_ids():
    c = LamportClock()
    c.tick("sent REQUEST A-1 to S2", seat="A-1")
    c.tick("sent REQUEST A-10 to S2", seat="A-10")
    c.tick("S1 got book A-1, A-2 for guest-1")
    assert [e["after"] for e in c.recent(10, "A-1")] == [1, 3]
    assert [e["after"] for e in c.recent(10, "a-10")] == [2]
