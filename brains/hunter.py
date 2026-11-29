"""The Hunter: the Planner plus one full time hunter (informed search and expected value).

The last Ultima is the hunter; the other three are collectors (the one
before the hunter is the Planner's scout until all own ATMs are found).

The hunter
* Hunts with the whole bank's eyes: every loaded rival any teammate saw in
  the last MEMORY_TICKS is remembered with its predicted way home. For each
  one the hunter finds the meeting point (brains/interception.py; a rival
  out of sight is moved on along its route by the ticks since it was seen)
  and drives to the one worth most by the expected value check
  (brains/expected_value.py), never more than MAX_DRIVE_TICKS away. A
  rival in sight with no meeting point can still be chased if the hunter
  is faster. Once in line of fire it shoots while driving on.
* Lost from sight: it keeps driving to the last meeting point for
  LOST_TARGET_TICKS, then gives up (it remembers that one target only, no
  memory of banks).
* Nothing to hunt: it waits on a road about PATROL_DISTANCE_M from a
  rival vault, on the side facing the map center, where loaded rivals
  drive home, and moves on to the next rival after PATROL_WAIT_TICKS
  there. It never explores (Arsen, after part 4): a collector is the
  Planner's scout instead, so the hunter stays near the action.
* Takes loot home once it is heavy, or when the day is ending and it
  carries cash, and goes home to reload when its ammo runs low.
* Buys firepower for the hunter (its own buying table; extra ammo was
  measured to be worth nothing, see HUNTER_UPGRADE_VALUES).

The collectors are Planner Ultimas, plus very good chances: an enemy in
line of fire carrying cash is shot when expected gain beats twice the
expected cost. They never leave their trip to chase.

The default fight rule (flee at 40 HP, repair, shoot back) still comes
first for every Ultima, the hunter included.

Every attack decision is written to self.decisions with its reason, for
the decision log in the viewer.
"""

from collections import Counter

from brains.astar import astar
from brains.driving import standing_at
from brains.expected_value import attack_check, hits_needed
from brains.exploration import heading_to
from brains.fighting import can_shoot, shoot_while, without
from brains.fill_rates import global_tick
from dataclasses import dataclass

from brains.interception import PredictedRoute, find_interception, guessed_speed, predict_route_home
from brains.planner import TIME_MARGIN_TICKS, Planner
from brains.shopping import Shopper
from engine import rules
from engine.actions import Move
from engine.geometry import distance, node_xy
from engine.movement import speed_with_cargo

GO_HOME_CARGO = rules.HEAVY_CARGO_FROM    # loot goes home once the hunter is "heavy"
LOST_TARGET_TICKS = 10
PATROL_DISTANCE_M = 300                   # how far from a rival vault it waits
PATROL_BAND_M = 50                        # intersections within this of that distance qualify
PATROL_WAIT_TICKS = 100
FIGHT_DISTANCE_GUESS_M = rules.SHOT_RANGE_M / 2   # at a meeting point: the middle of the range
COLLECTOR_MARGIN = 2.0                    # collectors attack only when gain > 2 x cost
# A collector does not chase: driving past, two Ultimas stay in line of fire
# 2 to 3 ticks (step 5.1), so with the 2 tick reload each side gets about 2 shots.
COLLECTOR_SHOTS = 2
FIGHT_GAP_TICKS = 20                      # a fight ends after this long without shots (CLAUDE.md, Experiments)
MEMORY_TICKS = 60                         # how long the bank remembers a loaded rival out of sight
MAX_DRIVE_TICKS = 40                      # the hunter never drives further than this to a fight (about 1.4 km)

# What one more tier is worth per tick to the hunter, measured at balancing
# (all 5 brains, 45 weeks, the hunter given the tier from Monday and buying
# nothing, against a hunter that buys nothing; CLAUDE.md Report notes):
# firepower tier 1 (5 hits kill instead of 7) +560 a week (measuring error
# 123; +245 at part 4 with the Gate B fights); ammo tier 1 +44 (86), not
# proven, so nothing. Tiers 2 and 3 not measured (nobody buys armor).
HUNTER_UPGRADE_VALUES = {
    "firepower": (560 / 3000, 0.0, 0.0),
}


@dataclass
class Sighting:
    """A loaded rival some teammate saw: the last look at it, and its predicted way home then."""
    rival: object               # the EnemySighting from the view
    seen_at: int                # week tick
    route: PredictedRoute | None


class Hunter(Planner):
    name = "Hunter"

    def __init__(self):
        super().__init__()
        self.hunter_shopper = Shopper(self.driver, HUNTER_UPGRADE_VALUES, self.everyday_log)
        self.chased = None          # (rival id, goal intersection, ticks left once out of sight)
        self.patrol_index = 0       # which rival vault it waits at
        self.patrol_waited = 0      # ticks waited at the current patrol spot
        self.patrol_spot = None     # where it waits now (worked out once per rival vault)
        self.decisions = []         # the decision log: dicts with day, tick, ultima, text (and the numbers)
        self.last_shot_tick = {}    # (own Ultima id, rival id) -> week tick of our last shot at it
        self.hunter_time = Counter()    # ticks the hunter spent on each job (personality stats)
        self.sightings = {}         # rival id -> Sighting: the bank's memory of loaded rivals
        self.hunt_nodes = 0         # thinking cost: interception searches (the Hunter's own method)
        self.hunter_ultima = None   # the hunter's id, fixed at day start

    @property
    def hunter_id(self):
        return self.hunter_ultima

    # Each tick

    def work_orders(self, calm) -> dict:
        self.remember_sightings(calm)
        hunter = next((u for u in calm.ultimas if u.id == self.hunter_id), None)
        collectors = without(calm, {self.hunter_id})
        orders = super().work_orders(collectors)
        self.add_good_chances(collectors, orders)
        if hunter is not None:
            orders[hunter.id] = self.hunter_order(calm, hunter)
        return orders

    def start_day(self, view) -> None:
        super().start_day(view)
        self.hunter_ultima = view.ultimas[-1].id   # fixed, even when it is dead or fighting
        self.scout_id = view.ultimas[-2].id        # a collector scouts, the hunter only hunts
        self.chased = None          # everyone starts the day at home
        self.patrol_spot = None
        self.sightings.clear()      # rivals went home at day end too

    def remember_sightings(self, view) -> None:
        """Every teammate's eyes feed the hunter: keep each loaded rival seen in the last MEMORY_TICKS.

        A rival seen again replaces its old memory; one seen empty is forgotten.
        """
        now = global_tick(view)
        for rival in view.enemies:
            if rival.cargo_label == "empty":
                self.sightings.pop(rival.id, None)
                continue
            route = predict_route_home(view, rival)
            if route is not None:
                self.hunt_nodes += route.nodes_expanded
            self.sightings[rival.id] = Sighting(rival, now, route)
        for rival_id in [r for r, seen in self.sightings.items() if now - seen.seen_at > MEMORY_TICKS]:
            del self.sightings[rival_id]

    def forget_the_dead(self, view) -> None:
        super().forget_the_dead(view)
        for ultima in view.ultimas:
            if ultima.respawn_left > 0 and ultima.id == self.hunter_id:
                self.chased = None
                self.hunter_shopper.forget(ultima.id)

    def stop_work(self, ultima_id) -> None:
        super().stop_work(ultima_id)
        if ultima_id == self.hunter_id:
            self.chased = None      # fleeing: the hunt is off
            self.hunter_shopper.forget(ultima_id)

    def log(self, view, ultima, how: str, rival, check, note: str = "") -> None:
        text = f"{ultima.id} {how} {rival.id} ({rival.cargo_label}{note}): {check.reason()}"
        self.decisions.append({"day": view.day, "tick": view.tick, "ultima": ultima.id, "text": text,
                               "how": how, "target": rival.id, "win_chance": check.duel.win,
                               "gain": check.gain, "cost": check.cost})

    def log_shot(self, view, ultima, how: str, rival, check) -> None:
        """Log the first shot of a new fight with this rival (later shots of the same fight are not logged)."""
        now = global_tick(view)
        last = self.last_shot_tick.get((ultima.id, rival.id))
        if last is None or now - last > FIGHT_GAP_TICKS:
            self.log(view, ultima, how, rival, check)
        self.last_shot_tick[(ultima.id, rival.id)] = now

    # Collectors: very good chances only

    def add_good_chances(self, collectors, orders) -> None:
        for ultima in collectors.ultimas:
            if ultima.id in self.fight.shots or not can_shoot(ultima):
                continue            # already fighting back, or cannot shoot
            best = self.best_shot(collectors, ultima, COLLECTOR_MARGIN, COLLECTOR_SHOTS)
            if best is None:
                continue
            rival, check = best
            order = orders.get(ultima.id)
            if order is None or isinstance(order, Move):   # a collect keeps its tick
                orders[ultima.id] = shoot_while(order, rival.id)
                self.log_shot(collectors, ultima, "takes a chance on", rival, check)

    def best_shot(self, view, ultima, margin: float, shots_each: int | None = None):
        """The loaded enemy in line of fire most worth shooting, with its check, or None."""
        best, best_value = None, 0.0
        for rival in view.enemies:
            if rival.id not in ultima.targets or rival.cargo_label == "empty":
                continue
            check = attack_check(ultima, rival, distance(ultima.xy, rival.xy), margin=margin,
                                 shots_each=shots_each)
            value = check.gain - margin * check.cost
            if check.attack and value > best_value:
                best, best_value = (rival, check), value
        return best

    # The hunter

    def hunter_order(self, view, hunter):
        shop_order = self.hunter_shopping(view, hunter)
        if shop_order is not None:
            self.hunter_time["shopping"] += 1
            return shop_order
        move = self.hunter_move(view, hunter)
        if not can_shoot(hunter):
            return move
        best = self.best_shot(view, hunter, margin=1.0)
        if best is None:
            return move
        rival, check = best
        self.log_shot(view, hunter, "attacks", rival, check)
        self.chased = (rival.id, heading_to(rival), LOST_TARGET_TICKS)
        return shoot_while(move, rival.id)

    def hunter_shopping(self, view, hunter):
        """At the vault with nothing to chase, the hunter may go and buy firepower or ammo."""
        alone = without(view, {u.id for u in view.ultimas if u.id != hunter.id})
        free = set() if self.chased else {hunter.id}
        return self.hunter_shopper.orders(alone, free).get(hunter.id)

    def hunter_move(self, view, hunter):
        """Where the hunter drives this tick (or None to wait)."""
        why_home = self.why_go_home(view, hunter)
        if why_home is not None:
            self.everyday_log.record(view, hunter.id, "drives home", why_home)
            self.chased = None
            self.hunter_time["going home"] += 1
            return self.go_home(view, hunter)
        goal = self.hunt_goal(view, hunter)
        if goal is None:
            return self.patrol(view, hunter)
        self.hunter_time["hunting"] += 1
        self.patrol_waited = 0
        if standing_at(hunter, goal):
            return None             # at the meeting point: it comes this way
        return self.driver.move_to(view, hunter, goal)

    def why_go_home(self, view, hunter) -> str | None:
        """The reason the hunter must drive home now, or None if it may keep hunting."""
        if hunter.cargo >= GO_HOME_CARGO:
            return f"it carries {hunter.cargo:.0f} loot, heavy enough to take home"
        if hunter.ammo < hits_for_one_kill(hunter):
            return f"only {hunter.ammo} shots left, it reloads at the vault"
        if hunter.cargo == 0:
            return None             # an empty hunter loses nothing at day end
        result = astar(view.known_map, heading_to(hunter), view.vault_node)
        self.measure_nodes += result.nodes_expanded
        if result.route is None:
            return "no known road home from here"
        speed = speed_with_cargo(hunter.cargo, hunter.cargo_capacity, hunter.top_speed)
        if result.route.length_m / speed + TIME_MARGIN_TICKS >= view.ticks_left:
            return f"the day is ending and it carries {hunter.cargo:.0f} loot"
        return None

    # Choosing a target

    def hunt_goal(self, view, hunter) -> int | None:
        """The intersection to drive to for the best target, or the last one remembered."""
        best = self.best_target(view, hunter)
        if best is not None:
            rival, goal, check, how, note = best
            if self.chased is None or self.chased[0] != rival.id:
                self.log(view, hunter, how, rival, check, note)
            self.chased = (rival.id, goal, LOST_TARGET_TICKS)
            return goal
        if self.chased is None:
            return None
        rival_id, goal, ticks_left = self.chased
        if ticks_left == 0 or any(e.id == rival_id for e in view.enemies):
            self.chased = None      # lost for too long, or in sight but no longer worth it
            return None
        self.chased = (rival_id, goal, ticks_left - 1)
        return goal

    def best_target(self, view, hunter):
        """(rival, goal, check, how, note) for the remembered loaded rival worth most, or None.

        The memory holds every loaded rival a teammate saw lately, those in
        sight right now included (seen 0 ticks ago).
        """
        now = global_tick(view)
        best, best_value = None, 0.0
        for seen in self.sightings.values():
            ticks_since_seen = now - seen.seen_at
            plan = self.plan_attack(view, hunter, seen, ticks_since_seen)
            if plan is None:
                continue
            goal, ticks_to_fight, how = plan
            if ticks_to_fight > MAX_DRIVE_TICKS:
                continue            # too far: never crosses the map for one target
            check = attack_check(hunter, seen.rival, FIGHT_DISTANCE_GUESS_M, ticks_to_fight)
            value = check.gain - check.cost
            if check.attack and value > best_value:
                note = f", seen {ticks_since_seen} ticks ago" if ticks_since_seen else ""
                best, best_value = (seen.rival, goal, check, how, note), value
        return best

    def plan_attack(self, view, hunter, seen, ticks_since_seen):
        """(goal, ticks until the fight, how) to reach this rival, or None if it cannot be caught.

        Chasing from behind needs the rival in sight now; a meeting point works from memory too.
        """
        if seen.route is not None:
            meeting = find_interception(view, hunter, seen.rival, ticks_since_seen, seen.route)
            if meeting is not None:
                self.hunt_nodes += meeting.nodes_expanded
                return meeting.node, meeting.hunter_ticks, "intercepts"
        if ticks_since_seen > 0:
            return None
        rival = seen.rival
        catch_ticks = ticks_to_catch(hunter, rival)
        if catch_ticks is None or heading_to(rival) not in view.known_map:
            return None
        return heading_to(rival), catch_ticks, "chases"

    # Waiting for targets

    def patrol(self, view, hunter):
        """Wait near a rival vault; after PATROL_WAIT_TICKS there, move on to the next rival."""
        self.hunter_time["waiting near a rival vault"] += 1
        if self.patrol_spot is None:
            spots = patrol_spots(view)
            if not spots:
                return self.go_home(view, hunter)
            self.patrol_spot = spots[self.patrol_index % len(spots)]
        self.everyday_log.record(view, hunter.id, "waits near a rival vault",
                                 f"nothing to hunt; it moves on after {PATROL_WAIT_TICKS} ticks there",
                                 about=self.patrol_spot)
        if standing_at(hunter, self.patrol_spot):
            self.patrol_waited += 1
            if self.patrol_waited >= PATROL_WAIT_TICKS:
                self.patrol_index += 1
                self.patrol_waited = 0
                self.patrol_spot = None
            return None
        move = self.driver.move_to(view, hunter, self.patrol_spot)
        if move is None:
            self.patrol_spot = None     # no known road there: pick again next tick
        return move


def hits_for_one_kill(hunter) -> int:
    """Hits it needs to kill a full HP rival with default armor (four at 30 damage, seven at 15)."""
    return hits_needed(rules.MAX_HP, hunter.firepower, rules.ARMOR)


def ticks_to_catch(hunter, rival) -> float | None:
    """Ticks to close in to the fight distance from behind, or None if the rival is as fast."""
    our_speed = speed_with_cargo(hunter.cargo, hunter.cargo_capacity, hunter.top_speed)
    gap = distance(hunter.xy, rival.xy) - FIGHT_DISTANCE_GUESS_M
    if gap <= 0:
        return 0.0
    closing_speed = our_speed - guessed_speed(rival)
    if closing_speed <= 0:
        return None
    return gap / closing_speed


def patrol_spots(view) -> list[int]:
    """For each rival vault on our map, the known intersection about PATROL_DISTANCE_M from
    it that lies closest to the map center (where loaded rivals come from)."""
    spots = []
    for bank, vault in enumerate(view.vault_nodes):
        if bank == view.bank or vault not in view.known_map:
            continue
        vault_xy = node_xy(view.known_map, vault)
        in_band = [node for node in view.known_nodes
                   if abs(distance(node_xy(view.known_map, node), vault_xy) - PATROL_DISTANCE_M) <= PATROL_BAND_M]
        if in_band:
            spots.append(min(in_band, key=lambda node: (distance(node_xy(view.known_map, node), (0.0, 0.0)), node)))
    return spots
