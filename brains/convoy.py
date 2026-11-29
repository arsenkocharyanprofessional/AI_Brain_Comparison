"""The Convoy: the Planner plus a courier (multi robot coordination, CLAUDE.md, Convoy).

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

The default fight rule still comes first for every Ultima. Every meeting
and handover is logged with its reason (Convoy.decisions).
"""

from collections import Counter
from dataclasses import dataclass

from brains.assignment import AtmProblem, Worker
from brains.astar import astar
from brains.danger import DangerMap
from brains.driving import Driver, standing_at
from brains.exploration import heading_to
from brains.fill_rates import global_tick
from brains.meeting import MeetingPoint, soonest_meeting, travel_ticks
from brains.planner import TIME_MARGIN_TICKS, Planner
from engine import rules
from engine.actions import Handover
from engine.geometry import distance, node_xy
from engine.movement import speed_with_cargo

MIN_MEETING_CASH = 100        # first guess: less is not worth the courier's drive
MIN_GAIN_TICKS = 10           # first guess: collector's saving minus courier's detour, at least
RECHECK_TICKS = 10            # a collector heading home is checked again this often
MEETING_SLACK_TICKS = 10      # a meeting not done this long after it was due is given up
CONVOY_DANGER_WEIGHT = 2.0    # a street near a rival seen lately counts as 3 times as long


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
        self.stats = Counter()      # meetings, handovers, cash handed over, meetings given up

    def start_day(self, view) -> None:
        super().start_day(view)
        self.courier_id = view.ultimas[-1].id     # fixed, even when it is dead or fighting
        self.scout_id = view.ultimas[-2].id       # another Ultima scouts, so the courier stays central
        self.give_up_meeting(view, "the day ended")
        self.last_checked.clear()
        self.danger.clear()

    # Each tick

    def work_orders(self, calm) -> dict:
        self.danger.remember(calm)
        orders = super().work_orders(calm)
        courier = ultima_by_id(calm, self.courier_id)
        if courier is None:
            self.give_up_meeting(calm, "the courier is fighting, repairing or dead")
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
            orders[courier.id] = self.drive_or_wait(calm, courier, calm.vault_node)
        elif self.courier_is_idle(courier):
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
            if ultima.id == courier.id or not self.heading_home_with_cash(view, ultima):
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
                 f"at {plan.point.node} in {plan.point.ticks:.0f} ticks instead of {plan.home:.0f} ticks home: "
                 f"free {plan.saved:.0f} ticks sooner, the courier's detour {plan.detour:.0f} ticks",
                 cash=giver.cargo, saved=plan.saved, detour=plan.detour)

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
        return {giver.id: self.drive_or_wait(view, giver, self.meeting.node),
                courier.id: self.drive_or_wait(view, courier, self.meeting.node)}

    def hand_over(self, view, giver, courier) -> dict:
        self.stats["handovers"] += 1
        self.stats["cash handed over"] += giver.cargo
        self.log(view, giver, "hands over", f"{giver.cargo:.0f} cash to the courier {courier.id}",
                 cash=giver.cargo)
        del self.trips[giver.id]    # free again: the next CSP run plans its next trip from here
        self.last_plan_tick = None  # plan now, not in up to 25 ticks
        self.meeting = None
        return {giver.id: Handover(courier.id)}     # the courier keeps its own plan's order

    # The courier between meetings

    def courier_is_idle(self, courier) -> bool:
        """No trip, not exploring, not shopping and empty: the Planner would park it at the vault.

        An empty courier has nothing to lose at the day end, so it may wait out there until then.
        """
        busy = (courier.id in self.trips or courier.id in self.explorer.targets
                or courier.id in self.shopper.going_to)
        return not busy and courier.cargo == 0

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
