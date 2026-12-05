"""The Convoy: the Planner plus a courier (multi robot coordination, the game rules, Convoy).

The last Ultima is the courier: a working courier (Arsen's choice after a
test where a courier that never collected cost about 2700 a week). It
collects like every other Ultima and also takes teammates' cash:

* With no trip and nothing to explore, it waits in the middle of the
  bank's known ATMs (the known intersection closest to their average
  position), where collectors finish their trips (Arsen: "about the middle
  of the ATMs"), instead of at the vault.
* A collector that has finished its trip and drives home with at least
  MIN_MEETING_CASH may meet the courier instead: the meeting point search
  (brains/meeting.py) finds where both can be soonest, avoiding streets
  near rivals seen lately. The meeting is arranged only if the ticks the
  collector saves minus the courier's detour (to the meeting point and on
  to where it was going: its next stop, or the vault) are at least
  MIN_GAIN_TICKS; a courier with no trip has nothing else to do, so it has
  no detour. The courier also needs room for the cash and must still be
  able to bring it home before the day ends.
* Both drive to the meeting point; once within handover range (30 m) the
  collector hands over its cash and is free again (the CSP plans its next
  trip from there), and the courier carries on with its own plan, bringing
  the cash home with its own. One meeting at a time.
* A meeting is given up if the collector or the courier is taken over by
  the fight rule, dies, or they have not met MEETING_SLACK_TICKS after both
  should have been there; the collector then drives home as usual.

Cash rescue: an Ultima carrying at least MIN_RESCUE_CASH that was shot at
looks for a teammate to take its cash (the one they can meet soonest;
Arsen: only when it can really save). The same meeting search gives the
meeting point, and the rescue starts only if they can meet and hand over
before the attacked Ultima is expected to die (hits it can still take x
reload / the rivals' hit chance, from the rules) and before it could reach
home anyway. Both drive to the meeting point, the attacked one shooting back
on the way; within 30 m it hands over its cash (an empty Ultima is no
longer worth robbing) and the helper takes the cash home. A rescue is given
up when either dies, the helper is attacked or must flee, the attacked
Ultima has no more cash, nobody shot at it for RESCUE_QUIET_TICKS, or they
have not met MEETING_SLACK_TICKS after it was due. One rescue at a time;
it comes before courier meetings.

The default fight rule still comes first for every Ultima, except that a
rescue may send a fleeing Ultima to its helper instead of home. Every
meeting, rescue and handover is logged with its reason (Convoy.decisions).
"""

from collections import Counter
from dataclasses import dataclass

from brains.assignment import AtmProblem, Worker
from brains.astar import astar
from brains.danger import DangerMap
from brains.driving import Driver, meters_to_heading, standing_at
from brains.exploration import heading_to
from brains.expected_value import hits_needed
from brains.fighting import FLEE_HP, can_shoot, living_only, shoot_while, without
from brains.fill_rates import global_tick
from brains.meeting import MeetingPoint, soonest_meeting, travel_ticks
from brains.planner import TIME_MARGIN_TICKS, Planner
from engine import rules
from engine.actions import Handover, Move
from engine.geometry import distance, node_xy
from engine.shooting import hit_chance
from engine.movement import speed_with_cargo

MIN_MEETING_CASH = 100        # first guess: less is not worth the courier's drive
MIN_GAIN_TICKS = 10           # first guess: collector's saving minus courier's detour, at least
RECHECK_TICKS = 10            # a collector heading home is checked again this often
MEETING_SLACK_TICKS = 10      # a meeting not done this long after it was due is given up
CONVOY_DANGER_WEIGHT = 2.0    # a street near a rival seen lately counts as 3 times as long
MIN_RESCUE_CASH = 100         # first guess: less is not worth a teammate's drive
RESCUE_QUIET_TICKS = 2 * rules.RELOAD_TICKS + 1   # no shot for two reloads: the attack is over


@dataclass(frozen=True)
class MeetingPlan:
    point: MeetingPoint
    home: float               # ticks the collector needs to drive home instead
    saved: float              # ticks the collector is free sooner
    detour: float             # extra ticks the courier spends

    @property
    def gain(self) -> float:
        return self.saved - self.detour


@dataclass
class Rescue:
    victim: str               # the attacked Ultima with cash
    helper: str               # the teammate that takes it
    node: int                 # where they meet
    due: float                # week tick by which both should be there


@dataclass
class Meeting:
    giver: str                # the collector handing over
    node: int                 # where they meet
    due: float                # week tick by which both should be there


class Convoy(Planner):
    name = "Convoy"

    def __init__(self):
        super().__init__()
        # Every rival bank counts as dangerous: the Convoy keeps no beliefs about banks.
        self.danger = DangerMap(lambda bank: 1.0, CONVOY_DANGER_WEIGHT)
        self.safe_driver = Driver(self.danger.street_cost)   # for meetings and the courier
        self.courier_id = None
        self.meeting = None
        self.last_checked = {}      # collector id -> week tick of its last meeting check
        self.wait_spot = None
        self.wait_spot_atms = 0     # how many known ATMs the wait spot was worked out from
        self.decisions = []         # the decision log: dicts with day, tick, ultima, text (and the numbers)
        self.meeting_nodes = 0      # thinking cost: meeting point searches
        self.stats = Counter()      # meetings, handovers, cash handed over, rescues, cash rescued, given up
        self.rescue = None
        self.taking_home = set()    # helpers driving rescued cash home
        self.last_shot_at = {}      # own Ultima id -> week tick it was last shot at

    def start_day(self, view) -> None:
        super().start_day(view)
        self.courier_id = view.ultimas[-1].id     # fixed, even when it is dead or fighting
        self.scout_id = view.ultimas[-2].id       # another Ultima scouts, so the courier stays central
        self.give_up_meeting(view, "the day ended")
        self.give_up_rescue(view, "the day ended")
        self.taking_home.clear()
        self.last_checked.clear()
        self.danger.clear()

    # Each tick

    def decide(self, view) -> dict:
        orders = super().decide(view)
        self.rescue_orders(living_only(view), orders)
        return orders

    def work_orders(self, calm) -> dict:
        self.danger.remember(calm)
        for ultima in calm.ultimas:
            if ultima.id in self.taking_home and (ultima.cargo == 0 or standing_at(ultima, calm.vault_node)):
                self.taking_home.discard(ultima.id)
        orders = super().work_orders(without(calm, self.taking_home))
        for ultima in calm.ultimas:
            if ultima.id in self.taking_home:
                orders[ultima.id] = self.drive_or_wait(calm, ultima, calm.vault_node)
        courier = ultima_by_id(calm, self.courier_id)
        if courier is None or courier.id in self.taking_home or self.in_rescue(courier.id):
            self.give_up_meeting(calm, "the courier is fighting, repairing, dead or helping")
            return orders
        if self.meeting is not None:
            self.check_meeting(calm, courier)
        if self.meeting is None:
            self.arrange_meeting(calm, courier)
        if self.meeting is not None:
            orders.update(self.meeting_orders(calm, courier))
        elif courier.id not in self.trips and courier.cargo > 0:
            # Teammates' cash with no trip of its own: the Planner would send it exploring with it.
            self.stop_work(courier.id)
            self.everyday_log.record(calm, courier.id, "drives home",
                                     f"it carries {courier.cargo:.0f} of its teammates' cash and has no trip")
            orders[courier.id] = self.drive_or_wait(calm, courier, calm.vault_node)
        elif self.courier_is_idle(courier):
            self.everyday_log.record(calm, courier.id, "waits among its ATMs",
                                     "the courier has no trip; from the middle of the known own ATMs "
                                     "it reaches collectors sooner")
            orders[courier.id] = self.drive_or_wait(calm, courier, self.wait_spot_for(calm))
        return orders

    # Meetings

    def heading_home_with_cash(self, view, ultima) -> bool:
        return (self.trips.get(ultima.id) == [] and ultima.cargo >= MIN_MEETING_CASH
                and not standing_at(ultima, view.vault_node))

    def arrange_meeting(self, view, courier) -> None:
        now = global_tick(view)
        best = None
        for ultima in view.ultimas:
            busy = ultima.id == courier.id or self.in_rescue(ultima.id) or ultima.id in self.taking_home
            if busy or not self.heading_home_with_cash(view, ultima):
                continue
            if now - self.last_checked.get(ultima.id, -RECHECK_TICKS) < RECHECK_TICKS:
                continue
            self.last_checked[ultima.id] = now
            plan = self.plan_meeting(view, ultima, courier)
            if plan is not None and (best is None or plan.gain > best[1].gain):
                best = (ultima, plan)
        if best is None:
            return
        giver, plan = best
        self.meeting = Meeting(giver.id, plan.point.node, now + plan.point.ticks)
        self.stats["meetings"] += 1
        self.log(view, giver, "meets the courier",
                 f"in {plan.point.ticks:.0f} ticks instead of {plan.home:.0f} ticks home: "
                 f"free {plan.saved:.0f} ticks sooner, the courier's detour {plan.detour:.0f} ticks",
                 cash=giver.cargo, saved=plan.saved, detour=plan.detour, node=plan.point.node)

    def plan_meeting(self, view, giver, courier):
        """The MeetingPlan if a meeting is worth it, else None."""
        if courier.cargo_capacity - courier.cargo < giver.cargo:
            return None             # no room for all of it
        cost = self.danger.street_cost
        giver_ticks, giver_nodes = travel_ticks(view, giver, cost, view.ticks_left)
        home = giver_ticks.get(view.vault_node)
        self.meeting_nodes += giver_nodes
        if home is None:
            return None
        courier_ticks, courier_nodes = travel_ticks(view, courier, cost, home)
        self.meeting_nodes += courier_nodes
        point = soonest_meeting(giver_ticks, courier_ticks)
        if point is None:
            return None
        saved = home - (point.ticks + 1)        # the handover takes a tick
        if saved < MIN_GAIN_TICKS:
            return None             # not worth it even if the courier lost nothing
        detour = self.courier_detour(view, courier, point, giver.cargo)
        if detour is None or saved - detour < MIN_GAIN_TICKS:
            return None
        if not self.courier_home_in_time(view, courier, point, giver.cargo):
            return None
        return MeetingPlan(point, home, saved, detour)

    def courier_detour(self, view, courier, point, cash: float) -> float | None:
        """Extra ticks the courier spends: to the meeting and on to where it was going, minus going there directly."""
        stops = self.trips.get(courier.id)
        if stops is None and self.courier_is_idle(courier):
            return 0.0              # it had nothing else to do
        if stops is None:
            # Exploring or shopping: it drops that to meet, then must take the cash home.
            home = self.drive_ticks(view, point.node, view.vault_node, courier.cargo + cash, courier)
            return None if home is None else point.receiver_ticks + home
        goal = stops[0] if stops else view.vault_node
        direct = self.drive_ticks(view, heading_to(courier), goal, courier.cargo, courier)
        onward = self.drive_ticks(view, point.node, goal, courier.cargo + cash, courier)
        if direct is None or onward is None:
            return None
        return point.receiver_ticks + onward - direct

    def courier_home_in_time(self, view, courier, point, cash: float) -> bool:
        """After the meeting, can the courier finish the rest of its trip and be home before the day ends?"""
        stops = self.trips.get(courier.id) or []
        cargo = min(courier.cargo + cash, courier.cargo_capacity)
        now = global_tick(view)
        expected = {atm: self.learner.expected_cash(atm, now) for atm in stops}
        worker = Worker(courier.id, point.node, cargo, courier.cargo_capacity, courier.top_speed)
        problem = AtmProblem(view.known_map, view.vault_node, [worker], expected, ticks_left=0)
        rest = problem.ticks_in_order(worker, stops) if stops else self.drive_ticks(
            view, point.node, view.vault_node, cargo, courier)
        self.measure_nodes += problem.route_nodes
        return rest is not None and point.ticks + 1 + rest + TIME_MARGIN_TICKS < view.ticks_left

    def drive_ticks(self, view, start: int, goal: int, cargo: float, ultima) -> float | None:
        """Ticks to drive the shortest known route with this cargo (plain lengths), or None."""
        result = astar(view.known_map, start, goal)
        self.measure_nodes += result.nodes_expanded
        if result.route is None:
            return None
        speed = speed_with_cargo(min(cargo, ultima.cargo_capacity), ultima.cargo_capacity, ultima.top_speed)
        return result.route.length_m / speed

    def check_meeting(self, view, courier) -> None:
        """Give up the meeting if it can no longer happen as planned."""
        giver = ultima_by_id(view, self.meeting.giver)
        if giver is None:
            self.give_up_meeting(view, "the collector is fighting, repairing or dead")
        elif self.trips.get(giver.id) != [] or giver.cargo == 0:
            self.give_up_meeting(view, "the collector is no longer heading home with cash")
        elif courier.cargo_capacity - courier.cargo < giver.cargo:
            self.give_up_meeting(view, "the courier has no room")
        elif global_tick(view) > self.meeting.due + MEETING_SLACK_TICKS:
            self.give_up_meeting(view, "they did not meet in time")

    def give_up_meeting(self, view, reason: str) -> None:
        if self.meeting is None:
            return
        self.stats["given up"] += 1
        self.decisions.append({"day": view.day, "tick": view.tick, "ultima": self.meeting.giver,
                               "text": f"{self.meeting.giver} gives up meeting the courier: {reason}",
                               "how": "gives up"})
        self.meeting = None         # the collector simply drives home (its Planner order)

    def meeting_orders(self, view, courier) -> dict:
        giver = ultima_by_id(view, self.meeting.giver)
        if distance(giver.xy, courier.xy) <= rules.HANDOVER_RANGE_M:
            return self.hand_over(view, giver, courier)
        return {giver.id: self.drive_to_meet(view, giver, self.meeting.node),
                courier.id: self.drive_to_meet(view, courier, self.meeting.node)}

    def hand_over(self, view, giver, courier) -> dict:
        self.stats["handovers"] += 1
        self.stats["cash handed over"] += giver.cargo
        self.log(view, giver, "hands over", f"{giver.cargo:.0f} cash to the courier {courier.id}",
                 cash=giver.cargo)
        del self.trips[giver.id]    # free again: the next CSP run plans its next trip from here
        self.last_plan_tick = None  # plan now, not in up to 25 ticks
        self.meeting = None
        return {giver.id: Handover(courier.id)}     # the courier keeps its own plan's order

    # Cash rescue

    def in_rescue(self, ultima_id) -> bool:
        return self.rescue is not None and ultima_id in (self.rescue.victim, self.rescue.helper)

    def rescue_orders(self, view, orders: dict) -> None:
        """Start, carry on or give up the rescue; its orders replace the plan's for both Ultimas."""
        now = global_tick(view)
        for ultima in view.ultimas:
            if ultima.shot_by:
                self.last_shot_at[ultima.id] = now
        if self.rescue is not None:
            self.check_rescue(view, now)
        if self.rescue is None:
            self.start_rescue(view, now)
        if self.rescue is None:
            return
        victim = ultima_by_id(view, self.rescue.victim)
        helper = ultima_by_id(view, self.rescue.helper)
        if distance(victim.xy, helper.xy) <= rules.HANDOVER_RANGE_M:
            self.finish_rescue(view, victim, helper, orders)
            return
        orders[victim.id] = self.fight_back_while(victim, self.drive_to_meet(view, victim, self.rescue.node))
        orders[helper.id] = self.drive_to_meet(view, helper, self.rescue.node)

    def start_rescue(self, view, now) -> None:
        for victim in view.ultimas:
            if not victim.shot_by or victim.cargo < MIN_RESCUE_CASH or victim.id in self.taking_home:
                continue
            best = None
            for helper in view.ultimas:
                if not self.can_help(view, helper, victim):
                    continue
                point = self.rescue_point(view, victim, helper)
                if point is not None and (best is None or point.ticks < best[1].ticks):
                    best = (helper, point)
            if best is None:
                continue
            helper, point = best
            if self.meeting is not None and {victim.id, helper.id} & {self.meeting.giver, self.courier_id}:
                self.give_up_meeting(view, "a rescue comes first")
            self.rescue = Rescue(victim.id, helper.id, point.node, now + point.ticks)
            self.stats["rescues"] += 1
            self.log(view, victim, "calls for rescue",
                     f"{helper.id} meets it in {point.ticks:.0f} ticks, before it is expected to die "
                     f"in {self.ticks_to_live(view, victim):.0f}", cash=victim.cargo, helper=helper.id)
            return

    def can_help(self, view, helper, victim) -> bool:
        repairing = standing_at(helper, view.vault_node) and helper.hp < rules.MAX_HP
        return (helper.id != victim.id and not helper.shot_by and helper.hp > FLEE_HP and helper.ammo > 0
                and not repairing and helper.id not in self.taking_home
                and helper.cargo_capacity - helper.cargo >= MIN_RESCUE_CASH)

    def ticks_to_live(self, view, victim) -> float:
        """Expected ticks before the shooters land the hits it can still take (from the rules)."""
        shooters = [enemy for enemy in view.enemies if enemy.id in victim.shot_by]
        if not shooters:
            return 0.0
        hit = sum(hit_chance(min(distance(victim.xy, s.xy), rules.SHOT_RANGE_M)) for s in shooters)
        return rules.RELOAD_TICKS * hits_needed(victim.hp, rules.FIREPOWER, victim.armor) / hit

    def rescue_point(self, view, victim, helper) -> MeetingPoint | None:
        """Where they can meet and hand over before it is expected to die and before it could be home."""
        cost = self.danger.street_cost
        deadline = self.ticks_to_live(view, victim) - 1       # the handover takes a tick
        victim_ticks, victim_nodes = travel_ticks(view, victim, cost, deadline)
        helper_ticks, helper_nodes = travel_ticks(view, helper, cost, deadline)
        self.meeting_nodes += victim_nodes + helper_nodes
        point = soonest_meeting(victim_ticks, helper_ticks)
        home = victim_ticks.get(view.vault_node)
        if point is None or (home is not None and home <= point.ticks):
            return None             # no meeting in time, or home is as close
        return point

    def check_rescue(self, view, now) -> None:
        victim = ultima_by_id(view, self.rescue.victim)
        helper = ultima_by_id(view, self.rescue.helper)
        if victim is None or helper is None:
            self.give_up_rescue(view, "one of them died")
        elif helper.shot_by or helper.hp <= FLEE_HP:
            self.give_up_rescue(view, "the helper is under fire")
        elif victim.cargo == 0:
            self.give_up_rescue(view, "no cash left to save")
        elif now - self.last_shot_at.get(victim.id, now) > RESCUE_QUIET_TICKS:
            self.give_up_rescue(view, "the attack is over")
        elif now > self.rescue.due + MEETING_SLACK_TICKS:
            self.give_up_rescue(view, "they did not meet in time")

    def give_up_rescue(self, view, reason: str) -> None:
        if self.rescue is None:
            return
        self.stats["rescues given up"] += 1
        self.decisions.append({"day": view.day, "tick": view.tick, "ultima": self.rescue.victim,
                               "text": f"{self.rescue.victim} gives up its rescue: {reason}",
                               "how": "gives up rescue"})
        self.rescue = None

    def finish_rescue(self, view, victim, helper, orders) -> None:
        self.stats["rescue handovers"] += 1
        self.stats["cash rescued"] += victim.cargo
        self.log(view, victim, "is rescued", f"{victim.cargo:.0f} cash handed to {helper.id}", cash=victim.cargo)
        orders[victim.id] = Handover(helper.id)
        orders[helper.id] = self.drive_or_wait(view, helper, view.vault_node)
        self.stop_work(helper.id)   # its trip waits: the rescued cash goes home first
        self.taking_home.add(helper.id)
        self.rescue = None

    def fight_back_while(self, ultima, order):
        """Shoot back at a shooter still in line of fire while driving, as the default fight rule does."""
        shooters = [enemy for enemy in ultima.shot_by if enemy in ultima.targets]
        if shooters and can_shoot(ultima):
            return shoot_while(order, shooters[0])
        return order

    # The courier between meetings

    def courier_is_idle(self, courier) -> bool:
        """No trip, not exploring, not shopping and empty: the Planner would park it at the vault.

        An empty courier has nothing to lose at the day end, so it may wait out there until then.
        """
        busy = (courier.id in self.trips or courier.id in self.explorer.targets
                or courier.id in self.shopper.going_to)
        return not busy and courier.cargo == 0

    def drive_to_meet(self, view, ultima, goal: int):
        """Like drive_or_wait, but mid street it turns around when that way is cheaper,
        as the meeting search allowed (the driver always drives on to the street's end)."""
        if ultima.edge is None or standing_at(ultima, goal):
            return self.drive_or_wait(view, ultima, goal)
        back, ahead = ultima.edge[0], ultima.edge[1]
        cost = self.danger.street_cost
        behind = astar(view.known_map, back, goal, cost)
        onward = astar(view.known_map, ahead, goal, cost)
        self.meeting_nodes += behind.nodes_expanded + onward.nodes_expanded
        if behind.route is None or onward.route is None:
            return self.drive_or_wait(view, ultima, goal)
        if ultima.progress_m + behind.route.length_m < meters_to_heading(view, ultima) + onward.route.length_m:
            return Move(behind.route.path)
        return self.drive_or_wait(view, ultima, goal)

    def drive_or_wait(self, view, ultima, goal: int):
        if standing_at(ultima, goal):
            return None
        return self.safe_driver.move_to(view, ultima, goal)

    def wait_spot_for(self, view) -> int:
        """The known intersection closest to the average position of the known own ATMs."""
        atms = [atm for atm in self.learner.low if atm in view.known_map]
        if not atms:
            return view.vault_node
        if self.wait_spot is None or len(atms) != self.wait_spot_atms:
            spots = [node_xy(view.known_map, atm) for atm in atms]
            middle = (sum(x for x, _ in spots) / len(spots), sum(y for _, y in spots) / len(spots))
            known = [node for node in view.known_nodes if node in view.known_map]
            self.wait_spot = min(known, key=lambda node: (distance(node_xy(view.known_map, node), middle), node))
            self.wait_spot_atms = len(atms)
        return self.wait_spot

    def log(self, view, ultima, how: str, details: str, **numbers) -> None:
        self.decisions.append({"day": view.day, "tick": view.tick, "ultima": ultima.id,
                               "text": f"{ultima.id} {how} {details}", "how": how, **numbers})


def ultima_by_id(view, ultima_id):
    return next((ultima for ultima in view.ultimas if ultima.id == ultima_id), None)
