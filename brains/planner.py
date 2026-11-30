"""The Planner: the shared base alone (the control brain). It never attacks.

Every Ultima is always in one of these modes:
* Trip: it has a list of own ATMs to visit. It drives to the next one,
  collects, moves on, and after the last one drives home. Cash drops into
  the vault automatically when it gets there.
* Explore: no trip, so it drives to the frontier to find streets and ATMs.
* Wait: no trip and nothing left to explore, so it parks at the vault.

One Ultima, the scout, gets no trips until the bank has found all its
ATMS_PER_BANK ATMs (the bank knows how many it owns). Without it, free
Ultimas were called back to a trip long before reaching the frontier, and
banks still missed 1 to 4 of their ATMs on Friday.

Trips come from the CSP (brains/assignment.py), planned only for Ultimas
without a trip. The CSP runs again when one of them has just finished a
trip, a new own ATM was found, or every REPLAN_EVERY_TICKS ticks while some
Ultima has no trip (ATMs keep filling).

A trip can be dropped at any moment: its unvisited ATMs simply go back to
the pool for the next CSP run, and the Ultima drives home with what it
carries. This happens when the cargo is full, the trip would end too
late, or the default fight rule (brains/fighting.py) sends it fleeing home.
The fight rule decides first each tick; Ultimas it takes over (fighting,
fleeing, repairing) are left out of planning for that tick. A dead Ultima
loses its trip, and its ATMs go back to the pool.

Shopping (brains/shopping.py) comes next: a free Ultima at the vault may
drive to a shop and buy speed or cargo when the shared buy rule says it
pays off before Friday. Shopping Ultimas are left out of planning too.

Each of these everyday decisions is written to the decision log with its
reason (brains/decision_log.py), once when it starts, for the replay viewer.
"""

from brains.assignment import AtmProblem, Worker, assign_atms
from brains.base import Brain
from brains.decision_log import DecisionLog, merged
from brains.driving import Driver, standing_at
from brains.exploration import FrontierExplorer, heading_to
from brains.fighting import FightRule, add_shots, living_only, without
from brains.fill_rates import FillRateLearner, global_tick
from brains.shopping import Shopper
from engine import rules
from engine.actions import Collect
from engine.layout import ATMS_PER_BANK
from engine.movement import speed_with_cargo
from engine.geometry import distance, node_xy

# First guesses, to tune at Gate A.
# What one more tier is worth per tick for one Ultima (tier 1, 2, 3), measured
# in step 5.6: 5 Planners on 9 layouts with every Ultima upgraded all week.
# Cargo tiers 2 and 3 showed no measurable gain (trips rarely fill 600).
UPGRADE_VALUES = {
    "speed": (191 / 3000, 171 / 3000, 129 / 3000),
    "cargo": (91 / 3000, 0.0, 0.0),
}
MIN_TRIP_CASH = 100          # a trip only visits ATMs expected to hold at least this much
REPLAN_EVERY_TICKS = 25
# shortcut: a fixed safety margin for arrival rounding (each stop can waste
# part of a tick) and mid street starts; measure day end losses at Gate A.
TIME_MARGIN_TICKS = 10
FULL_EPSILON = 1e-6


class Planner(Brain):
    name = "Planner"

    def __init__(self):
        self.learner = FillRateLearner()
        self.explorer = FrontierExplorer()
        self.driver = Driver()
        self.everyday_log = DecisionLog()   # trips, exploring, shopping, fleeing ... (step 6.5)
        self.fight = self.make_fight_rule()
        self.shopper = Shopper(self.driver, UPGRADE_VALUES, self.everyday_log)
        self.trips = {}             # Ultima id -> ATMs still to visit; [] means driving home
        self.day = None
        self.own_atms_known = 0
        self.last_plan_tick = None
        self.scout_id = None
        self.csp_nodes = 0          # thinking cost: CSP search nodes
        self.measure_nodes = 0      # thinking cost: nodes used to measure drives

    def make_fight_rule(self) -> FightRule:
        return FightRule(self.driver)

    def decision_log(self) -> list:
        # Brains built on the Planner keep their own decisions (attacks, meetings ...) in self.decisions.
        return merged(self.everyday_log.entries, getattr(self, "decisions", []))

    # Each tick

    def decide(self, view) -> dict:
        if view.day != self.day:
            self.start_day(view)
        self.learner.observe(view)
        self.forget_the_dead(view)
        view = living_only(view)
        fight_orders = self.fight.orders(view)
        self.log_fight_rule(view, fight_orders)
        for ultima_id in self.fight.leaving_work:
            self.stop_work(ultima_id)
        orders = self.work_orders(without(view, fight_orders))
        add_shots(orders, self.fight.shots)     # shooting back while driving on
        orders.update(fight_orders)
        self.everyday_log.end_tick()
        return orders

    def work_orders(self, calm) -> dict:
        """Shopping, trips, exploring and waiting for the Ultimas the fight rule left alone.

        Brains built on the Planner add their personality here.
        """
        free = {u.id for u in calm.ultimas if u.id not in self.trips and not self.is_scout(calm, u)}
        shop_orders = self.shopper.orders(calm, free)
        orders = self.plan_orders(without(calm, shop_orders))
        orders.update(shop_orders)
        return orders

    def log_fight_rule(self, view, fight_orders) -> None:
        """Log fleeing, repairing and shooting back (a brain's own fight moves log themselves)."""
        for ultima in view.ultimas:
            at_vault = standing_at(ultima, view.vault_node)
            taken_over = ultima.id in fight_orders
            if taken_over and self.fight.must_flee(ultima) and not at_vault:
                if ultima.ammo == 0:
                    why = "no ammo left"
                else:
                    why = f"HP {ultima.hp}, it flees at {self.fight.flee_hp} or below"
                self.everyday_log.record(view, ultima.id, "flees home", why)
            elif taken_over and at_vault and ultima.hp < rules.MAX_HP:
                self.everyday_log.record(view, ultima.id, "repairs at the vault",
                                         f"HP {ultima.hp} of {rules.MAX_HP}")
            elif ultima.id in self.fight.shots:
                enemy = self.fight.shots[ultima.id]
                self.everyday_log.record(view, ultima.id, "shoots back",
                                         f"{enemy} shot at it and is in line of fire", about=enemy)

    def forget_the_dead(self, view) -> None:
        for ultima in view.ultimas:
            if ultima.respawn_left > 0:
                self.everyday_log.forget(ultima.id)
                self.trips.pop(ultima.id, None)   # its ATMs go back to the pool
                self.explorer.forget(ultima.id)
                self.fight.forget(ultima.id)
                self.shopper.forget(ultima.id)

    def stop_work(self, ultima_id) -> None:
        """Fleeing or chasing: drop the trip (or stop exploring); the fight rule drives it."""
        if ultima_id in self.trips:
            self.drop_stops(ultima_id)
        self.explorer.forget(ultima_id)
        self.shopper.forget(ultima_id)

    def plan_orders(self, view) -> dict:
        """Trips, exploring and waiting, for the Ultimas the fight rule left alone."""
        finished = self.finish_trips(view)
        orders = self.collect_orders(view)
        if self.should_plan(view, finished):
            self.plan_trips(view)
        for ultima in view.ultimas:
            if ultima.id not in orders:
                orders[ultima.id] = self.trip_order(view, ultima)
        free = {ultima.id for ultima in view.ultimas if ultima.id not in self.trips}
        exploring = self.explorer.orders(view, free)
        for ultima in view.ultimas:
            if ultima.id not in free:
                continue
            move = exploring.get(ultima.id)
            if move is not None:
                self.log_exploring(view, ultima)
                orders[ultima.id] = move
            else:
                self.everyday_log.record(view, ultima.id, "waits at the vault",
                                         "no trip worth driving and nothing left to explore")
                orders[ultima.id] = self.go_home(view, ultima)
        return orders

    def log_exploring(self, view, ultima) -> None:
        if self.is_scout(view, ultima):
            found = len(self.learner.low)
            self.everyday_log.record(view, ultima.id, "scouts",
                                     f"the bank has found {found} of its {ATMS_PER_BANK} ATMs")
        else:
            self.everyday_log.record(view, ultima.id, "explores",
                                     "no trip worth driving now, and unknown streets remain")

    def start_day(self, view) -> None:
        """Every Ultima starts the day at the vault, so old trips are void."""
        self.day = view.day
        self.everyday_log.new_day()
        self.scout_id = view.ultimas[-1].id   # fixed, even when it is dead or fighting
        self.trips.clear()
        self.last_plan_tick = None

    def finish_trips(self, view) -> set:
        """Ultimas that have just come home from a trip are free again."""
        finished = set()
        for ultima in view.ultimas:
            if self.trips.get(ultima.id) == [] and standing_at(ultima, view.vault_node):
                del self.trips[ultima.id]
                finished.add(ultima.id)
        return finished

    # Trips

    def collect_orders(self, view) -> dict:
        """At the trip's next ATM: collect, unless that would make the Ultima late home.

        Checked again at every stop with the cash really seen, so an Ultima
        never collects cash it cannot bring home before the day ends.
        """
        orders = {}
        for ultima in view.ultimas:
            stops = self.trips.get(ultima.id)
            if not stops or not standing_at(ultima, stops[0]):
                continue
            atm = stops.pop(0)
            cash_now = view.atm_cash_here[atm]
            # The ATM fills once more before the collect happens.
            cash_then = min(rules.ATM_CAP, cash_now + self.learner.rate(atm))
            taken = min(cash_then, ultima.cargo_capacity - ultima.cargo)
            cargo_after = ultima.cargo + taken
            why_home = "its trip is done"
            if not self.trip_fits(view, ultima, atm, cargo_after, stops):
                self.drop_stops(ultima.id)
                if not self.trip_fits(view, ultima, atm, cargo_after, []):
                    # even straight home would be late with this cash: leave it
                    self.everyday_log.record(view, ultima.id, "leaves the cash at this ATM",
                                    "it could not bring it home before the day ends")
                    continue
                if stops and cargo_after >= ultima.cargo_capacity - FULL_EPSILON:
                    why_home = "its cargo is full"
                elif stops:
                    why_home = "the rest of its trip would end too late"
            self.learner.collected(view, atm, cash_left=cash_then - taken)
            orders[ultima.id] = Collect()
            if not self.trips[ultima.id]:
                self.everyday_log.record(view, ultima.id, "drives home",
                                         f"{why_home}, carrying about {cargo_after:.0f} cash")
        return orders

    def trip_fits(self, view, ultima, here, cargo, stops) -> bool:
        """After collecting here: room for the next stops, and home before the day ends.

        The next stops' cash is judged as of now; it is checked again on arrival.
        """
        if stops and cargo >= ultima.cargo_capacity - FULL_EPSILON:
            return False
        now = global_tick(view)
        expected = {atm: self.learner.expected_cash(atm, now) for atm in stops}
        worker = Worker(ultima.id, here, cargo, ultima.cargo_capacity, ultima.top_speed)
        problem = AtmProblem(view.known_map, view.vault_node, [worker], expected, ticks_left=0)
        self.measure_nodes += problem.route_nodes
        if stops:
            ticks = problem.ticks_in_order(worker, stops)   # ends at the vault
        else:
            ticks = problem.meters(here, view.vault_node) / speed_with_cargo(
                cargo, ultima.cargo_capacity, ultima.top_speed)
        ticks_after_collect = view.ticks_left - 1
        return ticks <= ticks_after_collect - TIME_MARGIN_TICKS

    def drop_stops(self, ultima_id) -> None:
        """Give up the rest of the trip and drive home. Its ATMs return to the pool."""
        self.trips[ultima_id] = []

    def trip_order(self, view, ultima):
        """Drive to the next ATM on the trip, or home after the last one."""
        stops = self.trips.get(ultima.id)
        if stops is None:
            return None  # free: handled by explore or wait
        if not stops:
            return self.go_home(view, ultima)
        move = self.driver.move_to(view, ultima, stops[0])
        if move is None:
            self.drop_stops(ultima.id)
            self.everyday_log.record(view, ultima.id, "drives home", "no known road to its next ATM")
            return self.go_home(view, ultima)
        return move

    def go_home(self, view, ultima):
        if standing_at(ultima, view.vault_node):
            return None
        return self.driver.move_to(view, ultima, view.vault_node)

    # Planning

    def should_plan(self, view, finished) -> bool:
        free = [u for u in view.ultimas if u.id not in self.trips and not self.is_scout(view, u)]
        if not free:
            return False
        own_atms_known = len(self.learner.low)
        new_atm = own_atms_known > self.own_atms_known
        self.own_atms_known = own_atms_known
        due = self.last_plan_tick is None or view.tick - self.last_plan_tick >= REPLAN_EVERY_TICKS
        return bool(finished) or new_atm or due

    def candidate_atms(self, view, free) -> dict:
        """ATMs worth a trip: not on anyone's trip, on the known map, enough cash expected.

        Cash is judged at the earliest arrival: straight line from the
        nearest free Ultima at empty speed (it keeps filling on the way).
        """
        busy = {atm for stops in self.trips.values() for atm in stops}
        now = global_tick(view)
        candidates = {}
        for atm in self.learner.low:
            if atm in busy or atm not in view.known_map:
                continue
            atm_xy = node_xy(view.known_map, atm)
            nearest_m = min(distance(ultima.xy, atm_xy) for ultima in free)
            arrival = now + int(nearest_m / rules.SPEED_M_PER_TICK)
            cash = self.learner.expected_cash(atm, arrival)
            if cash >= MIN_TRIP_CASH:
                candidates[atm] = cash
        return candidates

    def is_scout(self, view, ultima) -> bool:
        still_searching = len(self.learner.low) < ATMS_PER_BANK
        return still_searching and ultima.id == self.scout_id

    def plan_trips(self, view) -> None:
        self.last_plan_tick = view.tick
        free = [u for u in view.ultimas if u.id not in self.trips and not self.is_scout(view, u)]
        candidates = self.candidate_atms(view, free)
        if not candidates:
            return
        workers = [Worker(ultima.id, heading_to(ultima), ultima.cargo, ultima.cargo_capacity, ultima.top_speed)
                   for ultima in free]
        ticks_left = view.ticks_left - TIME_MARGIN_TICKS
        assignment = assign_atms(view.known_map, view.vault_node, workers, candidates, ticks_left)
        self.csp_nodes += assignment.csp_nodes
        self.measure_nodes += assignment.route_nodes
        for ultima_id, stops in assignment.trips.items():
            if stops:
                self.trips[ultima_id] = list(stops)
                self.explorer.forget(ultima_id)
                cash = sum(candidates[atm] for atm in stops)
                ticks = assignment.trip_ticks[ultima_id]
                self.everyday_log.record(view, ultima_id, "plans a trip",
                                f"{count_text(len(stops), 'ATM')}, about {cash:.0f} cash expected, "
                                f"home in about {ticks:.0f} ticks", about=tuple(stops))


def count_text(count: int, thing: str) -> str:
    """1 ATM, 3 ATMs."""
    return f"{count} {thing}" if count == 1 else f"{count} {thing}s"
