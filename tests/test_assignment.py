"""Step 3.4 check: ATM assignment as a CSP (MRV, forward checking)."""

import itertools
import random

import pytest

import brains.assignment as assignment
from brains.assignment import AtmProblem, Worker, assign_atms
from brains.astar import astar
from engine import rules
from engine.actions import Collect, Move
from engine.game import play_tick
from engine.state import create_state_from_file


@pytest.fixture(scope="module")
def state():
    return create_state_from_file(1)


def idle_workers(bank, count=None):
    ultimas = bank.ultimas[:count] if count else bank.ultimas
    return [Worker(ultima.id, bank.vault.node, 0.0) for ultima in ultimas]


def brute_force_best(problem):
    """Try every way to give each ATM to a worker or skip it; keep the best valid one."""
    choices = [worker.id for worker in problem.workers] + [None]
    workers = {worker.id: worker for worker in problem.workers}
    best = None
    for picks in itertools.product(choices, repeat=len(problem.atms)):
        trips = {worker_id: [] for worker_id in workers}
        for atm, worker_id in zip(problem.atms, picks):
            if worker_id is not None:
                trips[worker_id].append(atm)
        if not all(problem.fits(workers[w], atms) for w, atms in trips.items() if atms):
            continue
        cash = sum(problem.expected_cash[atm] for atms in trips.values() for atm in atms)
        longest = max(problem.trip_ticks(workers[w], atms) for w, atms in trips.items())
        if best is None or (cash, -longest) > (best[0] + 1e-6, -best[1]) or (
                abs(cash - best[0]) <= 1e-6 and longest < best[1] - 1e-9):
            best = (cash, longest)
    return best


def test_finds_the_same_best_answer_as_brute_force(state):
    rng = random.Random(4)
    for trial in range(40):
        bank = state.banks[trial % 5]
        atms = rng.sample([atm.node for atm in bank.atms], 5)
        expected_cash = {atm: rng.uniform(50, 300) for atm in atms}
        workers = idle_workers(bank, 3)
        ticks_left = rng.randint(250, 600)
        result = assign_atms(state.graph, bank.vault.node, workers, expected_cash, ticks_left)
        problem = AtmProblem(state.graph, bank.vault.node, workers, expected_cash, ticks_left)
        best_cash, best_longest = brute_force_best(problem)
        cash = sum(expected_cash[atm] for trip in result.trips.values() for atm in trip)
        assert cash == pytest.approx(best_cash)
        # The split is judged in Nearest Neighbor order; 2 opt then only shortens it.
        workers_by_id = {worker.id: worker for worker in workers}
        longest_in_search = max(problem.trip_ticks(workers_by_id[w], list(trip)) for w, trip in result.trips.items())
        assert longest_in_search == pytest.approx(best_longest)
        assert max(result.trip_ticks.values()) <= best_longest + 1e-6


def test_every_known_atm_is_assigned_when_there_is_room(state):
    for bank in state.banks:
        expected_cash = {atm.node: 100.0 for atm in bank.atms}
        result = assign_atms(state.graph, bank.vault.node, idle_workers(bank), expected_cash, 3000)
        assigned = sorted(atm for trip in result.trips.values() for atm in trip)
        assert assigned == sorted(expected_cash) and result.skipped == ()


def test_every_trip_respects_cargo_and_time(state):
    rng = random.Random(5)
    for bank in state.banks:
        expected_cash = {atm.node: rng.uniform(100, 300) for atm in bank.atms}
        workers = [Worker(u.id, bank.vault.node, rng.choice([0.0, 200.0])) for u in bank.ultimas]
        result = assign_atms(state.graph, bank.vault.node, workers, expected_cash, 450)
        for worker in workers:
            trip = result.trips[worker.id]
            assert worker.cargo + sum(expected_cash[atm] for atm in trip) <= rules.CARGO_CAPACITY + 1e-6
            assert result.trip_ticks[worker.id] <= 450


def test_loads_are_balanced_by_the_longest_trip(state):
    """Full ATMs (300) and 600 cargo: each of the 4 Ultimas takes exactly 2."""
    bank = state.banks[0]
    expected_cash = {atm.node: 300.0 for atm in bank.atms}
    result = assign_atms(state.graph, bank.vault.node, idle_workers(bank), expected_cash, 600)
    assert sorted(len(trip) for trip in result.trips.values()) == [2, 2, 2, 2]


def test_atm_off_the_known_map_is_skipped(state):
    bank = state.banks[0]
    known = bank.knowledge.streets
    far_atm = bank.atms[0].node
    assert far_atm not in known
    result = assign_atms(known, bank.vault.node, idle_workers(bank), {far_atm: 300.0}, 600)
    assert result.skipped == (far_atm,)


def test_node_limit_still_gives_a_valid_answer(state, monkeypatch):
    monkeypatch.setattr(assignment, "MAX_NODES", 12)
    bank = state.banks[1]
    expected_cash = {atm.node: 250.0 for atm in bank.atms}
    result = assign_atms(state.graph, bank.vault.node, idle_workers(bank), expected_cash, 600)
    assert result.csp_nodes <= 12
    assert all(ticks <= 600 for ticks in result.trip_ticks.values())


def test_trip_time_estimate_matches_a_real_drive():
    """Drive the planned trip in the engine and compare with the estimate."""
    state = create_state_from_file(1)
    bank = state.banks[0]
    ultima = bank.ultimas[0]
    atms = sorted(atm.node for atm in bank.atms)[:2]
    for atm in atms:
        state.atms_by_node[atm].fill_rate = 0.0       # keep the cash exactly as expected
        state.atms_by_node[atm].cash = 250.0
    worker = Worker(ultima.id, bank.vault.node, 0.0)
    problem = AtmProblem(state.graph, bank.vault.node, [worker], {atm: 250.0 for atm in atms}, 600)
    estimate = problem.trip_ticks(worker, atms)

    stops = problem.visit_order(worker, atms) + [bank.vault.node]
    ticks = 0
    for stop in stops:
        path = astar(state.graph, ultima.node, stop).route.path
        while ultima.node != stop or ultima.edge is not None:
            heading = ultima.node if ultima.edge is None else ultima.edge[1]
            play_tick(state, {ultima.id: Move(path[path.index(heading):])})
            ticks += 1
        if stop != bank.vault.node:
            play_tick(state, {ultima.id: Collect()})
            ticks += 1
    assert bank.vault.cash == rules.STARTING_VAULT_CASH + 500
    # Each arrival wastes the rest of that tick's driving, at most 1 tick per stop.
    assert estimate <= ticks <= estimate + len(stops)
