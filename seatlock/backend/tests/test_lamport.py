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
