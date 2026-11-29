"""The Tactician: the Planner plus Expectimax in fights (CLAUDE.md, Tactician).

It never starts a fight. When a rival shoots at one of its Ultimas, every
tick of that fight it asks the fight search (brains/expectimax.py) what to
do, and the nearest teammate comes to help.

A fight
* starts when a rival shoots at an own Ultima, and lasts while that rival
  is in sight and within range (50 m, straight line) of an own Ultima
  outside its vault's safe zone. Beyond that the search would say the
  fight is over too.
* Fighters: the own Ultimas within range of the rival (at most 2, the one
  it attacked first) and the rivals attacking them (at most 2).
* Each tick the search picks a move for every own fighter, and the brain
  turns it into a real order: toward = drive along the streets that bring
  it closest to the rival; hold = stand still; away = drive home when the
  way home leads away from the rival, otherwise along the streets that
  take it furthest from the rival. Every
  fighter shoots its target whenever it can (the rival with the least HP
  in line of fire). Trips are kept, not dropped: once the fight is over
  the Ultima carries on with its work.
* Help: while only one own Ultima is in range, the nearest healthy
  teammate within HELP_MAX_TICKS of driving drives to the rival. Once it
  is within range it is a fighter too, and the search plans both (2
  against 1).

Every other Ultima follows the default fight rule (repair at the vault,
flee at 40 HP, shoot back), so a wounded Ultima still goes home to repair
once its fight is over.

What the view does not show is guessed: rival armor and firepower are the
defaults, its ammo is 12 minus the shots we saw it fire in this fight, it
is ready to shoot unless it shot at us last tick, and its last move comes
from how its distance to us changed.

Every decision is written to self.decisions with the cash value of each
option, for the decision log in the viewer.
"""

from dataclasses import dataclass, field

from brains.astar import astar
from brains.driving import meters_to_heading
from brains.expected_value import expected_loot
from brains.expectimax import Expectimax, Fighter
from brains.exploration import heading_to
from brains.fighting import FLEE_HP, FightRule, can_shoot, shoot_while, without
from brains.interception import guessed_speed, hunter_ticks_to
from brains.planner import Planner
from brains.shopping import INCOME_PER_ULTIMA_TICK
from engine import rules
from engine.actions import Move
from engine.geometry import distance, node_xy
from engine.layout import SAFE_ZONE_RADIUS_M
from engine.movement import speed_with_cargo

HELP_MAX_TICKS = 20           # a teammate further away than this does not come to help
MAX_FIGHTERS_A_SIDE = 2
HOLD_BAND_M = 3               # a rival that moved less than this towards or away from us held
STREET_STEPS = 3              # intersections planned ahead when driving toward or away along the streets


@dataclass
class Fight:
    rival: str
    attacked: str                     # the own Ultima it shot at first
    shots_seen: int = 0               # shots it fired at us in this fight (for its ammo guess)
    helper: str | None = None
    last_gap_m: float | None = None   # its distance to the attacked Ultima last tick
    last_move: str = "toward"         # an attacker comes at us until we see otherwise
    fighters: list = field(default_factory=list)


class Tactician(Planner):
    name = "Tactician"

    def make_fight_rule(self) -> FightRule:
        return TacticsRule(self.driver)

    @property
    def decisions(self) -> list:
        return self.fight.decisions

    @property
    def tactics_nodes(self) -> int:
        """Thinking cost of the Tactician's own method: Expectimax nodes."""
        return self.fight.search_nodes


class TacticsRule(FightRule):
    """The default fight rule, with every fight against a rival planned by the search."""

    def __init__(self, driver):
        super().__init__(driver)
        self.search = Expectimax()
        self.fights = {}              # rival id -> Fight
        self.decisions = []
        self.search_nodes = 0
        self.help_ticks = 0           # ticks teammates spent driving to help (personality stats)

    def orders(self, view) -> dict:
        self.update_fights(view)
        orders = {}
        for fight in list(self.fights.values()):
            orders.update(self.fight_orders(view, fight, taken=set(orders)))
            orders.update(self.helper_orders(view, fight, taken=set(orders)))
        default = super().orders(without(view, set(orders)))
        orders.update(default)
        return orders

    # Which fights are going on

    def update_fights(self, view) -> None:
        enemies = {enemy.id: enemy for enemy in view.enemies}
        for ultima in view.ultimas:
            for rival_id in ultima.shot_by:
                if rival_id not in enemies:
                    continue
                fight = self.fights.setdefault(rival_id, Fight(rival_id, attacked=ultima.id))
                fight.shots_seen += 1
        for rival_id, fight in list(self.fights.items()):
            rival = enemies.get(rival_id)
            fight.fighters = [] if rival is None else self.own_fighters(view, fight, rival)
            if not fight.fighters:
                del self.fights[rival_id]       # out of sight, dead, or out of range: over

    def own_fighters(self, view, fight, rival) -> list:
        """Own Ultimas in range of this rival and outside their safe zone, the attacked one first."""
        vault_xy = node_xy(view.known_map, view.vault_node)
        in_range = [u for u in view.ultimas
                    if distance(u.xy, rival.xy) <= rules.SHOT_RANGE_M
                    and distance(u.xy, vault_xy) > SAFE_ZONE_RADIUS_M]
        in_range.sort(key=lambda u: (u.id != fight.attacked, distance(u.xy, rival.xy)))
        return in_range[:MAX_FIGHTERS_A_SIDE]

    # The search's picture of a fight

    def fight_orders(self, view, fight, taken: set) -> dict:
        ours = [u for u in fight.fighters if u.id not in taken]
        if not ours:
            return {}
        rivals = self.rivals_against(view, ours, fight)
        anchor = ours[0]
        main_rival = next(r for r in rivals if r.id == fight.rival)
        line = line_through(anchor.xy, main_rival.xy)
        fighters = ([self.own_fighter(view, u, main_rival, line) for u in ours]
                    + [self.rival_fighter(view, r, anchor, line) for r in rivals])
        plan = self.search.plan(fighters)
        self.search_nodes += plan.nodes
        self.remember_rival_moves(fight, anchor, main_rival)
        orders = {}
        for ultima in ours:
            move = plan.moves.get(ultima.id, "hold")
            orders[ultima.id] = self.order_for(view, ultima, move, main_rival, rivals)
        self.log(view, fight, ours, plan)
        return orders

    def rivals_against(self, view, ours, fight) -> list:
        """The rivals of every current fight that are within range of our fighters (this one first)."""
        rivals = []
        for enemy in view.enemies:
            if enemy.id not in self.fights:
                continue
            if any(distance(enemy.xy, u.xy) <= rules.SHOT_RANGE_M for u in ours):
                rivals.append(enemy)
        rivals.sort(key=lambda enemy: enemy.id != fight.rival)
        return rivals[:MAX_FIGHTERS_A_SIDE]

    def own_fighter(self, view, ultima, rival, line) -> Fighter:
        return Fighter(
            ultima.id, True, line(ultima.xy), ultima.hp, ultima.ammo, ultima.reload_left,
            speed_with_cargo(ultima.cargo, ultima.cargo_capacity, ultima.top_speed),
            ultima.firepower, ultima.armor,
            at_stake=ultima.cargo + rules.RESPAWN_TICKS * INCOME_PER_ULTIMA_TICK,
            start_hp=ultima.hp, home_m=self.meters_to_safety(view, ultima, rival))

    def rival_fighter(self, view, rival, anchor, line) -> Fighter:
        fight = self.fights[rival.id]
        just_shot = any(rival.id in u.shot_by for u in view.ultimas)
        return Fighter(
            rival.id, False, line(rival.xy), rival.hp, max(0, rules.MAX_AMMO - fight.shots_seen),
            1 if just_shot else 0, guessed_speed(rival), rules.FIREPOWER, rules.ARMOR,
            at_stake=expected_loot(anchor, rival), start_hp=rival.hp, last_move=fight.last_move)

    def remember_rival_moves(self, fight, anchor, rival) -> None:
        """Did the rival come closer, hold or drive away since last tick? (for its next move's guess)"""
        gap = distance(anchor.xy, rival.xy)
        if fight.last_gap_m is not None:
            change = fight.last_gap_m - gap
            if change > HOLD_BAND_M:
                fight.last_move = "toward"
            elif change < -HOLD_BAND_M:
                fight.last_move = "away"
            else:
                fight.last_move = "hold"
        fight.last_gap_m = gap

    def meters_to_safety(self, view, ultima, rival) -> float | None:
        """Driving meters until the own safe zone, if the way home leads away from the rival."""
        result = astar(view.known_map, heading_to(ultima), view.vault_node)
        self.driver.search_nodes += result.nodes_expanded
        route = result.route
        if route is None:
            return None
        first_stop = node_xy(view.known_map, heading_to(ultima))
        next_stop = node_xy(view.known_map, route.path[1]) if len(route.path) > 1 else first_stop
        gap_now = distance(ultima.xy, rival.xy)
        if distance(first_stop, rival.xy) < gap_now or distance(next_stop, rival.xy) < gap_now:
            return None                         # home is past the rival
        # shortcut: the last 100 m of road stand in for the 100 m circle around the vault
        meters = meters_to_heading(view, ultima) + route.length_m
        return max(0.0, meters - SAFE_ZONE_RADIUS_M)

    # From the search's answer to a real order

    def order_for(self, view, ultima, move, main_rival, rivals):
        if move == "toward":
            order = street_order(view, ultima, main_rival, away=False)
        elif move == "away":
            order = self.away_order(view, ultima, main_rival)
        else:
            order = None
        target = self.target_in_line_of_fire(ultima, rivals)
        if target is not None and can_shoot(ultima):
            return shoot_while(order, target.id)
        return order

    def away_order(self, view, ultima, rival):
        if self.meters_to_safety(view, ultima, rival) is not None:
            return self.driver.move_to(view, ultima, view.vault_node)
        return street_order(view, ultima, rival, away=True)

    def target_in_line_of_fire(self, ultima, rivals):
        shootable = [r for r in rivals if r.id in ultima.targets]
        if not shootable:
            return None
        return min(shootable, key=lambda r: r.hp)

    # Help from a teammate

    def helper_orders(self, view, fight, taken: set) -> dict:
        if len(fight.fighters) >= MAX_FIGHTERS_A_SIDE:
            return {}
        rival = next(enemy for enemy in view.enemies if enemy.id == fight.rival)
        busy = taken | {u.id for f in self.fights.values() for u in f.fighters}
        helper = self.current_helper(view, fight, rival, busy)
        if helper is None:
            return {}
        order = self.driver.move_to(view, helper, heading_to(rival))
        if order is None:
            return {}
        self.help_ticks += 1
        return {helper.id: order}

    def current_helper(self, view, fight, rival, busy: set):
        """The teammate on its way, or the nearest one that can come in time."""
        by_id = {u.id: u for u in view.ultimas}
        if fight.helper in by_id and fight.helper not in busy and self.can_help(by_id[fight.helper]):
            return by_id[fight.helper]
        goal = heading_to(rival)
        if goal not in view.known_map:
            return None
        candidates = [u for u in view.ultimas if u.id not in busy and self.can_help(u)]
        ticks = {}
        for ultima in candidates:
            to_goal, _ = hunter_ticks_to(view, ultima, [goal])
            if goal in to_goal and to_goal[goal] <= HELP_MAX_TICKS:
                ticks[ultima.id] = to_goal[goal]
        if not ticks:
            fight.helper = None
            return None
        fight.helper = min(ticks, key=ticks.get)
        return by_id[fight.helper]

    def can_help(self, ultima) -> bool:
        return ultima.hp > FLEE_HP and ultima.ammo > 0 and not self.must_flee(ultima)

    # Decision log

    def log(self, view, fight, ours, plan) -> None:
        options = ", ".join(f"{'/'.join(joint)} {value:+.0f}" for joint, value in plan.option_values.items())
        chosen = ", ".join(f"{u.id} {plan.moves.get(u.id, 'hold')}" for u in ours)
        self.decisions.append({
            "day": view.day, "tick": view.tick, "ultima": ours[0].id, "rival": fight.rival,
            "moves": dict(plan.moves), "value": plan.value, "depth": plan.depth, "nodes": plan.nodes,
            "text": (f"fighting {fight.rival}: {chosen} (expected cash of each option: {options}; "
                     f"{plan.depth} ticks ahead)"),
        })


def street_order(view, ultima, rival, away: bool):
    path = street_path(view, ultima, rival, away)
    return Move(path) if path else None


def line_through(anchor_xy, toward_xy):
    """Position on the line from anchor to toward_xy, in meters (anchor at 0)."""
    dx, dy = toward_xy[0] - anchor_xy[0], toward_xy[1] - anchor_xy[1]
    length = (dx * dx + dy * dy) ** 0.5
    if length == 0:
        dx, dy, length = 1.0, 0.0, 1.0
    unit = (dx / length, dy / length)

    def position(xy):
        return (xy[0] - anchor_xy[0]) * unit[0] + (xy[1] - anchor_xy[1]) * unit[1]
    return position


def street_path(view, ultima, rival, away: bool) -> tuple:
    """A few intersections leading away from the rival (away) or toward it.

    Each step goes to the neighbour that gains most on the rival, and the
    path stops once none gains anything. For away the gain is the
    neighbour's distance to the rival minus ours (so we never drive past
    it); for toward, the other way round.
    """
    graph = view.known_map
    sign = 1 if away else -1

    def gain(node, from_xy):
        spot = node_xy(graph, node)
        return sign * (distance(spot, rival.xy) - distance(spot, from_xy))

    if ultima.edge is None:
        here = ultima.node
        path = []
    else:
        start, end, _ = ultima.edge
        here = max((start, end), key=lambda node: gain(node, ultima.xy))
        path = [here]
    for _ in range(STREET_STEPS):
        neighbours = [n for n in graph.successors(here) if n not in path and n != ultima.node]
        if not neighbours:
            break
        here_xy = node_xy(graph, here)
        best = max(neighbours, key=lambda node: gain(node, here_xy))
        if gain(best, here_xy) <= 0:
            break                               # no street gains anything more on the rival
        here = best
        path.append(here)
    return tuple(path)
