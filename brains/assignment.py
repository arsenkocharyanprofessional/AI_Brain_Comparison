"""Which Ultima collects from which ATM: a constraint satisfaction problem (shared base).

The CSP, as promised in Deliverable 2:
* Variables: the known own ATMs.
* Values: the Ultimas (or "skip" when no Ultima can take that ATM this trip).
* Constraints, per Ultima trip (start, its ATMs, then home to the vault):
  - cargo: the expected cash of its ATMs fits in its free cargo space,
  - time: the trip ends before the day does.

Solved by backtracking with:
* MRV (minimum remaining values): always decide next the ATM with the fewest
  Ultimas still able to take it, so dead ends show up early.
* Forward checking: after giving an ATM to an Ultima, remove that Ultima from
  every other ATM it can no longer take.

Among all valid assignments it keeps the best one: first the most expected
cash collected, then the shortest longest trip, which balances the work
between Ultimas (branch and bound: a branch that cannot beat the best found
so far is cut). It stops after MAX_NODES tries and returns the best so far.

Trip times use the real cargo slowdown. While searching, each trip is timed
in its Nearest Neighbor order (fast, asked thousands of times). The chosen
trips are then improved with 2 opt (brains/visit_order.py), which can only
make them shorter.
"""

import math
from dataclasses import dataclass

from brains.astar import drive_lengths
from brains.visit_order import nearest_neighbor, two_opt
from engine import rules
from engine.movement import speed_with_cargo

# Search nodes (one node = one ATM given to one Ultima, or skipped) per call.
# shortcut: a first guess; the exact thinking limit is an open item.
MAX_NODES = 5000
CASH_EPSILON = 1e-6


@dataclass(frozen=True)
class Worker:
    id: str
    start: int                # intersection it leaves from
    cargo: float              # cash already on board
    capacity: float = rules.CARGO_CAPACITY      # after shop upgrades
    top_speed: float = rules.SPEED_M_PER_TICK   # after shop upgrades


@dataclass(frozen=True)
class Assignment:
    trips: dict               # Ultima id -> ATM nodes in visit order (empty if none)
    trip_ticks: dict          # Ultima id -> estimated ticks for that trip
    skipped: tuple            # ATMs no Ultima takes this trip
    csp_nodes: int            # search nodes used by the CSP
    route_nodes: int          # search nodes used to measure drives
    orders_tried: int         # visit orders 2 opt tried


class AtmProblem:
    def __init__(self, known_map, vault: int, workers: list, expected_cash: dict, ticks_left: int):
        self.vault = vault
        self.workers = workers
        self.expected_cash = expected_cash
        self.ticks_left = ticks_left
        self.atms = sorted(expected_cash)
        self.route_nodes = 0
        self.drive = self.measure_drives(known_map)

    def measure_drives(self, known_map) -> dict:
        """drive[a][b]: meters from a to b, for every start, ATM and the vault."""
        spots = set(self.atms) | {self.vault}
        sources = spots | {worker.start for worker in self.workers}
        drive = {}
        for source in sorted(sources):
            if source not in known_map:
                continue  # an ATM not on known streets: unreachable for now
            drive[source], nodes = drive_lengths(known_map, source, spots)
            self.route_nodes += nodes
        return drive

    def meters(self, a: int, b: int) -> float:
        return self.drive.get(a, {}).get(b, math.inf)

    def visit_order(self, worker: Worker, atms: list) -> list:
        return nearest_neighbor(worker.start, atms, self.meters)

    def trip_ticks(self, worker: Worker, atms: list) -> float:
        """Trip time in the Nearest Neighbor order."""
        return self.ticks_in_order(worker, self.visit_order(worker, atms))

    def ticks_in_order(self, worker: Worker, order: list) -> float:
        """Driving time with the cargo slowdown, plus one tick to collect at each ATM."""
        if not order:
            return 0.0
        ticks = 0.0
        cargo = worker.cargo
        here = worker.start
        for atm in order + [self.vault]:
            ticks += self.meters(here, atm) / speed_with_cargo(cargo, worker.capacity, worker.top_speed)
            if atm != self.vault:
                cargo += self.expected_cash[atm]
                ticks += 1
            here = atm
        return ticks

    def fits(self, worker: Worker, atms: list) -> bool:
        cash = sum(self.expected_cash[atm] for atm in atms)
        if worker.cargo + cash > worker.capacity + CASH_EPSILON:
            return False
        return self.trip_ticks(worker, atms) <= self.ticks_left


class Search:
    """Backtracking with MRV, forward checking and branch and bound."""

    def __init__(self, problem: AtmProblem):
        self.problem = problem
        self.workers = {worker.id: worker for worker in problem.workers}
        self.nodes = 0
        self.best = None          # (cash, longest trip, trips) of the best full assignment

    def run(self) -> Assignment:
        problem = self.problem
        domains = {atm: [w.id for w in problem.workers if problem.fits(w, [atm])] for atm in problem.atms}
        trips = {w.id: [] for w in problem.workers}
        self.backtrack(trips, domains, undecided=list(problem.atms), cash=0.0)
        _, _, best_trips = self.best
        trips, trip_ticks = {}, {}
        orders_tried = 0
        for worker in problem.workers:
            def trip_time(order, worker=worker):
                return problem.ticks_in_order(worker, order)
            order, tried = two_opt(problem.visit_order(worker, best_trips[worker.id]), trip_time)
            trips[worker.id] = tuple(order)
            trip_ticks[worker.id] = trip_time(order)
            orders_tried += tried
        assigned = {atm for atms in best_trips.values() for atm in atms}
        return Assignment(
            trips=trips,
            trip_ticks=trip_ticks,
            skipped=tuple(atm for atm in problem.atms if atm not in assigned),
            csp_nodes=self.nodes,
            route_nodes=problem.route_nodes,
            orders_tried=orders_tried,
        )

    def out_of_nodes(self) -> bool:
        # Always finish at least one full assignment, so there is an answer.
        return self.best is not None and self.nodes >= MAX_NODES

    def longest_trip(self, trips: dict) -> float:
        return max(self.problem.trip_ticks(self.workers[w], atms) for w, atms in trips.items())

    def cannot_beat_best(self, trips, domains, undecided, cash) -> bool:
        if self.best is None:
            return False
        best_cash, best_longest, _ = self.best
        reachable_cash = cash + sum(self.problem.expected_cash[atm] for atm in undecided if domains[atm])
        if reachable_cash < best_cash - CASH_EPSILON:
            return True
        # Same cash at best: adding ATMs never shortens a trip.
        return reachable_cash <= best_cash + CASH_EPSILON and self.longest_trip(trips) >= best_longest

    def record_if_better(self, trips, cash) -> None:
        longest = self.longest_trip(trips)
        if self.best is not None:
            best_cash, best_longest, _ = self.best
            if cash < best_cash - CASH_EPSILON:
                return
            if cash <= best_cash + CASH_EPSILON and longest >= best_longest:
                return
        self.best = (cash, longest, {w: list(atms) for w, atms in trips.items()})

    def pick_atm(self, undecided, domains) -> int:
        """MRV: fewest Ultimas left; ties go to more cash, then the lower node id."""
        return min(undecided, key=lambda atm: (len(domains[atm]), -self.problem.expected_cash[atm], atm))

    def ordered_workers(self, atm, trips, domains) -> list:
        """Ultimas whose trip grows least first. Identical idle Ultimas are tried once."""
        tried_idle = set()
        candidates = []
        for worker_id in domains[atm]:
            worker = self.workers[worker_id]
            if not trips[worker_id]:
                same_spot = (worker.start, worker.cargo)
                if same_spot in tried_idle:
                    continue  # giving it to an identical idle twin would repeat the same search
                tried_idle.add(same_spot)
            added = self.problem.trip_ticks(worker, trips[worker_id] + [atm])
            candidates.append((added, worker_id))
        return [worker_id for _, worker_id in sorted(candidates)]

    def forward_check(self, worker_id, trips, domains, undecided) -> dict:
        """Remove this Ultima from every ATM it can no longer take on top of its trip."""
        worker = self.workers[worker_id]
        new_domains = dict(domains)
        for other in undecided:
            if worker_id in domains[other] and not self.problem.fits(worker, trips[worker_id] + [other]):
                new_domains[other] = [w for w in domains[other] if w != worker_id]
        return new_domains

    def backtrack(self, trips, domains, undecided, cash) -> None:
        if not undecided:
            self.record_if_better(trips, cash)
            return
        if self.cannot_beat_best(trips, domains, undecided, cash):
            return
        atm = self.pick_atm(undecided, domains)
        rest = [other for other in undecided if other != atm]
        for worker_id in self.ordered_workers(atm, trips, domains):
            if self.out_of_nodes():
                return
            self.nodes += 1
            trips[worker_id].append(atm)
            new_domains = self.forward_check(worker_id, trips, domains, rest)
            self.backtrack(trips, new_domains, rest, cash + self.problem.expected_cash[atm])
            trips[worker_id].pop()
        if self.out_of_nodes():
            return
        self.nodes += 1
        self.backtrack(trips, domains, rest, cash)   # skip this ATM


def assign_atms(known_map, vault: int, workers: list, expected_cash: dict, ticks_left: int) -> Assignment:
    """expected_cash: own ATM node -> cash we expect to find there."""
    problem = AtmProblem(known_map, vault, workers, expected_cash, ticks_left)
    return Search(problem).run()
