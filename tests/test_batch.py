"""The Stage 8 batch runner: which brain sits where (playing the games is checked by running the batch)."""

from collections import Counter

from engine import rules
from experiments.batch import BRAIN_NAMES, all_jobs, base_order, seat_brains


def test_base_order_is_seeded_and_holds_every_brain_once():
    assert base_order(7) == base_order(7)
    assert sorted(base_order(7)) == sorted(BRAIN_NAMES)


def test_layouts_get_different_base_orders():
    orders = {tuple(base_order(layout)) for layout in range(1, 31)}
    assert len(orders) > 10


def test_rotations_move_every_brain_one_seat_on():
    order = base_order(3)
    assert seat_brains(3, 0) == order
    assert seat_brains(3, 1) == [order[-1]] + order[:-1]


def test_every_brain_sits_in_every_seat_on_every_layout():
    for layout in range(1, 31):
        seen = {(seat, name) for rotation in range(rules.NUM_BANKS)
                for seat, name in enumerate(seat_brains(layout, rotation))}
        assert len(seen) == rules.NUM_BANKS * rules.NUM_BANKS


def test_150_games_put_each_brain_30_times_in_each_seat():
    jobs = all_jobs()
    assert len(jobs) == 150
    seats = Counter((seat, name) for layout, rotation in jobs
                    for seat, name in enumerate(seat_brains(layout, rotation)))
    assert set(seats.values()) == {30}
    assert len(seats) == 25
