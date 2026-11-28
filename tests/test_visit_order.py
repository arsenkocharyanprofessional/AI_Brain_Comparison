"""Step 3.5 check: visit order with Nearest Neighbor plus 2 opt."""

import itertools
import random

import pytest

from brains.assignment import AtmProblem, Worker
from brains.visit_order import nearest_neighbor, two_opt
from engine.state import create_state_from_file


def line_trip(start=0.0):
    """Toy map: spots on a straight line, distance = gap; trip ends back at 0."""
    def meters(a, b):
        return abs(a - b)

    def trip_time(order):
        stops = [start] + list(order) + [start]
        return sum(meters(a, b) for a, b in zip(stops, stops[1:]))

    return meters, trip_time


def test_2_opt_fixes_a_short_sighted_nearest_neighbor_order():
    meters, trip_time = line_trip()
    stops = [1, -1.5, 4]
    greedy = nearest_neighbor(0, stops, meters)
    assert greedy == [1, -1.5, 4] and trip_time(greedy) == 13
    improved, _ = two_opt(greedy, trip_time)
    assert trip_time(improved) == 11          # the best possible order


def test_empty_and_single_stop_trips():
    meters, trip_time = line_trip()
    assert two_opt([], trip_time)[0] == []
    assert two_opt([5], trip_time)[0] == [5]
    assert nearest_neighbor(0, [], meters) == []


@pytest.fixture(scope="module")
def real_trips():
    """Random trips of 3 to 8 ATMs with mixed cargo on all 3 map sizes."""
    rng = random.Random(11)
    trips = []
    for layout_number in (3, 13, 23):
        state = create_state_from_file(layout_number)
        for bank in state.banks:
            atm_nodes = [atm.node for atm in bank.atms]
            expected_cash = {atm: rng.uniform(20, 70) for atm in atm_nodes}
            worker = Worker("W", bank.vault.node, rng.choice([0.0, 100.0, 200.0]))
            problem = AtmProblem(state.graph, bank.vault.node, [worker], expected_cash, 600)
            for size in range(3, 9):
                trips.append((problem, worker, rng.sample(atm_nodes, size)))
    return trips


def test_2_opt_never_makes_a_trip_longer(real_trips):
    for problem, worker, stops in real_trips:
        greedy = problem.visit_order(worker, stops)
        improved, _ = two_opt(greedy, lambda order: problem.ticks_in_order(worker, order))
        assert sorted(improved) == sorted(stops)              # same ATMs, only the order changes
        assert problem.ticks_in_order(worker, improved) <= problem.ticks_in_order(worker, greedy)


def test_2_opt_gets_close_to_the_true_best_order(real_trips):
    """Compare with trying every order (up to 6 stops): on average within 3%."""
    gaps = []
    for problem, worker, stops in real_trips:
        if len(stops) > 6:
            continue  # trying every order gets slow beyond 6 stops
        def trip_time(order):
            return problem.ticks_in_order(worker, list(order))
        true_best = min(trip_time(order) for order in itertools.permutations(stops))
        improved, _ = two_opt(problem.visit_order(worker, stops), trip_time)
        assert trip_time(improved) >= true_best - 1e-9
        gaps.append(trip_time(improved) / true_best - 1)
    assert sum(gaps) / len(gaps) < 0.03
