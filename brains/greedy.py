"""Greedy: the simple baseline brain, used in tests to compare with the Planner.

Each Ultima acts on its own, with no plan and no teamwork:
* drive to the nearest known own ATM (by driving) and collect,
* go home when the cargo is full, or when the next ATM and the drive home
  would not fit in the day,
* explore (the shared frontier explorer) when it knows no ATM worth a visit.

Its only memory: it skips ATMs its bank emptied in the last
RECENTLY_EMPTIED_TICKS ticks. Without that it would keep collecting
crumbs at the same nearest ATM. It uses the default fight rule
(brains/fighting.py) and never buys.
"""

from brains.astar import astar, nearest_match
from brains.base import Brain
from brains.driving import Driver, meters_to_heading, standing_at
from brains.exploration import FrontierExplorer, heading_to
from brains.fighting import FightRule, add_shots, living_only, without
from brains.fill_rates import global_tick
from engine import rules
from engine.actions import Collect
from engine.movement import speed_with_cargo

RECENTLY_EMPTIED_TICKS = 150
TIME_MARGIN_TICKS = 10       # same safety margin as the Planner
FULL_EPSILON = 1e-6


class Greedy(Brain):
    name = "Greedy"

    def __init__(self):
        self.explorer = FrontierExplorer()
        self.driver = Driver()
        self.fight = FightRule(self.driver)
        self.targets = {}           # Ultima id -> ATM it drives to, or the vault when going home
        self.emptied_at = {}        # ATM node -> global tick its bank last collected there
        self.day = None
        self.search_nodes = 0       # thinking cost: nodes of the ATM searches

    def decide(self, view) -> dict:
        if view.day != self.day:
            self.day = view.day
            self.targets.clear()    # everyone starts the day at the vault
        for ultima in view.ultimas:
            if ultima.respawn_left > 0:
                self.forget(ultima.id)
        view = living_only(view)
        fight_orders = self.fight.orders(view)
        for ultima_id in self.fight.leaving_work:
            self.forget(ultima_id)  # the fight rule drives it home; it picks a new target later
        orders = self.plan_orders(without(view, fight_orders))
        add_shots(orders, self.fight.shots)     # shooting back while driving on
        orders.update(fight_orders)
        return orders

    def forget(self, ultima_id) -> None:
        self.targets.pop(ultima_id, None)
        self.explorer.forget(ultima_id)

    def plan_orders(self, view) -> dict:
        orders, exploring = {}, set()
        for ultima in view.ultimas:
            order = self.collect_or_arrive(view, ultima)
            if order is not None:
                orders[ultima.id] = order
                continue
            if ultima.id not in self.targets:
                self.pick_target(view, ultima)
            target = self.targets.get(ultima.id)
            if target is None:
                exploring.add(ultima.id)
            elif not standing_at(ultima, target):
                orders[ultima.id] = self.driver.move_to(view, ultima, target)
        orders.update(self.explorer.orders(view, exploring))
        return orders

    def collect_or_arrive(self, view, ultima):
        """At its target: collect at an ATM, or finish the trip at the vault."""
        target = self.targets.get(ultima.id)
        if target is None or not standing_at(ultima, target):
            return None
        del self.targets[ultima.id]
        if target == view.vault_node or not self.worth_a_visit(view, target):
            return None  # home, or a teammate emptied this ATM while it drove here
        self.emptied_at[target] = global_tick(view)
        return Collect()

    def worth_a_visit(self, view, node) -> bool:
        if view.atm_owners.get(node) != view.bank:
            return False
        emptied = self.emptied_at.get(node)
        return emptied is None or global_tick(view) - emptied >= RECENTLY_EMPTIED_TICKS

    def pick_target(self, view, ultima) -> None:
        cargo_full = ultima.cargo >= ultima.cargo_capacity - FULL_EPSILON
        atm = None
        if not cargo_full and any(self.worth_a_visit(view, node) for node in view.atm_owners):
            result = nearest_match(view.known_map, heading_to(ultima), lambda n: self.worth_a_visit(view, n))
            self.search_nodes += result.nodes_expanded
            if result.route is not None and self.fits_in_day(view, ultima, result.route):
                atm = result.route.path[-1]
        if atm is not None:
            self.targets[ultima.id] = atm
            self.explorer.forget(ultima.id)
        elif ultima.cargo > 0:
            self.targets[ultima.id] = view.vault_node
        # else: no target, so it explores

    def fits_in_day(self, view, ultima, route) -> bool:
        """Drive there, collect, drive home, all at the full cargo speed to be safe."""
        home = astar(view.known_map, route.path[-1], view.vault_node)
        self.search_nodes += home.nodes_expanded
        if home.route is None:
            return False
        meters = meters_to_heading(view, ultima) + route.length_m + home.route.length_m
        ticks = meters / speed_with_cargo(ultima.cargo_capacity, ultima.cargo_capacity, ultima.top_speed) + 1
        return ticks <= view.ticks_left - TIME_MARGIN_TICKS
