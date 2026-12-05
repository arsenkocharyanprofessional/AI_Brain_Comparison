"""The Tactician: the Planner plus Expectimax in fights (the game rules, Tactician).

It never starts a fight. When a rival shoots at one of its Ultimas, every
tick of that fight it asks the fight search (brains/expectimax.py) what to
do, and the nearest teammate comes to help.

A fight
* starts when a rival shoots at an own Ultima, and lasts while that rival
  is in sight and within range (75 m, straight line) of an own Ultima
  outside its vault's safe zone. Beyond that the search would say the
  fight is over too.
* Fighters: the own Ultimas within range of the rival (at most 2, the one
  it attacked first) and the rivals attacking them (at most 2).
* Each tick the search picks a move for every own fighter, and the brain
  turns it into a real order: toward = drive along the streets that bring
  it closest to the rival; hold = stand still; away = drive home when the
  way home leads away from the rival (or to a teammate coming to help,
  see Help), otherwise along the streets that take it furthest from the
  rival. Every
  fighter shoots its target whenever it can (the rival with the least HP
  in line of fire). Trips are kept, not dropped: once the fight is over
  the Ultima carries on with its work.
* Help: while only one own Ultima is in range, the nearest healthy
  teammate within HELP_MAX_TICKS of driving drives to the attacked
  Ultima, and the attacked Ultima's "away" drives toward the helper when
  that way leads away from the rival, so the two meet. Once the helper
  is within range it is a fighter too, and the search plans both (2
  against 1).

Every other Ultima follows the default fight rule (repair at the vault,
flee at 40 HP, shoot back), so a wounded Ultima still goes home to repair
once its fight is over.

What the view does not show is guessed: rival armor and firepower are the
defaults, its ammo is 12 minus the shots we saw it fire in this fight, it
is ready to shoot unless it shot at us last tick, and its last move comes
from how its distance to us changed.

Buying: the Planner's table plus armor and firepower, measured at balancing (see
TACTICIAN_UPGRADE_VALUES).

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
from brains.planner import UPGRADE_VALUES, Planner
from brains.shopping import INCOME_PER_ULTIMA_TICK, Shopper
from engine import rules
from engine.actions import Move
from engine.geometry import distance, node_xy
from engine.layout import SAFE_ZONE_RADIUS_M
from engine.movement import speed_with_cargo

HELP_MAX_TICKS = 20           # a teammate further away than this does not come to help
MAX_FIGHTERS_A_SIDE = 2
HOLD_BAND_M = 3               # a rival that moved less than this towards or away from us held
# What one more tier is worth per tick for one Ultima, measured at balancing
# (all 5 brains, 45 weeks, every Ultima given the tier from Monday; tuning notes
# Report notes): armor tier 1 +51 a week per Ultima (measuring error 26),
# firepower tier 1 +64 (26). Both below the price of 100, so the buy rule
# does not buy them; kept so the table says what was measured.
TACTICIAN_UPGRADE_VALUES = {**UPGRADE_VALUES, "armor": (51 / 3000, 0.0, 0.0), "firepower": (64 / 3000, 0.0, 0.0)}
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

    def __init__(self):
        super().__init__()
        self.shopper = Shopper(self.driver, TACTICIAN_UPGRADE_VALUES, self.everyday_log)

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
            helper = self.pick_helper(view, fight, taken=set(orders))
            orders.update(self.fight_orders(view, fight, set(orders), helper))
            if helper is not None:
                orders.update(self.helper_order(view, fight, helper))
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

    def fight_orders(self, view, fight, taken: set, helper) -> dict:
        ours = [u for u in fight.fighters if u.id not in taken]
        if not ours:
            return {}
        rivals = self.rivals_against(view, ours, fight)
        anchor = ours[0]
        main_rival = next(r for r in rivals if r.id == fight.rival)
        line = line_through(anchor.xy, main_rival.xy)
        ways_away = {u.id: self.way_away(view, u, main_rival, helper) for u in ours}
        fighters = ([self.own_fighter(u, line, ways_away[u.id]) for u in ours]
                    + [self.rival_fighter(view, r, anchor, line) for r in rivals])
        plan = self.search.plan(fighters)
        planned_rivals = rivals
        if plan is None and len(rivals) > 1:
            # Hard stop (brains/expectimax.py): plan against only the rival of this fight, far less work.
            planned_rivals = [main_rival]
            self.search_nodes += self.search.nodes      # the nodes of the search that was cut count too
            plan = self.search.plan(fighters[:len(ours) + 1])
        self.remember_rival_moves(fight, anchor, main_rival)
        if plan is None:
            self.log_hard_stop(view, fight, ours)
            return {}                   # still too much work: these fighters follow the default fight rule this tick
        self.search_nodes += plan.nodes
        orders = {}
        for ultima in ours:
            move = plan.moves.get(ultima.id, "hold")
            away_path, _ = ways_away[ultima.id]
            orders[ultima.id] = self.order_for(view, ultima, move, main_rival, rivals, away_path)
        self.log(view, fight, ours, plan, planned_rivals, rivals)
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

    def own_fighter(self, ultima, line, way_away) -> Fighter:
        _, home_m = way_away
        return Fighter(
            ultima.id, True, line(ultima.xy), ultima.hp, ultima.ammo, ultima.reload_left,
            speed_with_cargo(ultima.cargo, ultima.cargo_capacity, ultima.top_speed),
            ultima.firepower, ultima.armor,
            at_stake=ultima.cargo + rules.RESPAWN_TICKS * INCOME_PER_ULTIMA_TICK,
            start_hp=ultima.hp, home_m=home_m)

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

    def way_away(self, view, ultima, rival, helper) -> tuple:
        """Where "away" drives: (path, or None for the streets; meters to the safe zone, or None).

        To the teammate coming to help, if that way leads away from the
        rival; otherwise home, if that way does; otherwise along the
        streets away from the rival.
        """
        if helper is not None and helper.id != ultima.id:
            to_helper = self.path_away(view, ultima, heading_to(helper), rival)
            if to_helper is not None:
                return to_helper[0], None
        to_vault = self.path_away(view, ultima, view.vault_node, rival)
        if to_vault is None:
            return None, None
        path, meters = to_vault
        # shortcut: the last 100 m of road stand in for the 100 m circle around the vault
        return path, max(0.0, meters - SAFE_ZONE_RADIUS_M)

    def path_away(self, view, ultima, goal, rival):
        """(path, meters) of the shortest way to goal whose first two intersections are no closer
        to the rival than we are, or None. Mid street it may start by turning around."""
        gap_now = distance(ultima.xy, rival.xy)
        best = None
        for start, meters_to_start in street_ends(view, ultima):
            result = astar(view.known_map, start, goal)
            self.driver.search_nodes += result.nodes_expanded
            route = result.route
            if route is None:
                continue
            first_two = route.path[:2]
            if any(distance(node_xy(view.known_map, node), rival.xy) < gap_now for node in first_two):
                continue                        # that way passes the rival
            meters = meters_to_start + route.length_m
            if best is None or meters < best[1]:
                best = (route.path, meters)
        return best

    # From the search's answer to a real order

    def order_for(self, view, ultima, move, main_rival, rivals, away_path):
        if move == "toward":
            order = street_order(view, ultima, main_rival, away=False)
        elif move == "away":
            order = self.away_order(view, ultima, main_rival, away_path)
        else:
            order = None
        target = self.target_in_line_of_fire(ultima, rivals)
        if target is not None and can_shoot(ultima):
            return shoot_while(order, target.id)
        return order

    def away_order(self, view, ultima, rival, away_path):
        if away_path is None:
            return street_order(view, ultima, rival, away=True)
        if len(away_path) == 1 and ultima.edge is None:
            return None                         # already there (home, or where the helper heads)
        return Move(away_path)

    def target_in_line_of_fire(self, ultima, rivals):
        shootable = [r for r in rivals if r.id in ultima.targets]
        if not shootable:
            return None
        return min(shootable, key=lambda r: r.hp)

    # Help from a teammate

    def pick_helper(self, view, fight, taken: set):
        """The teammate on its way, or the nearest one that can reach the attacked Ultima in time.

        None once two of ours are already in range.
        """
        if len(fight.fighters) >= MAX_FIGHTERS_A_SIDE:
            return None
        busy = taken | {u.id for f in self.fights.values() for u in f.fighters}
        by_id = {u.id: u for u in view.ultimas}
        if fight.helper in by_id and fight.helper not in busy and self.can_help(by_id[fight.helper]):
            return by_id[fight.helper]
        goal = heading_to(fight.fighters[0])
        ticks = {}
        for ultima in view.ultimas:
            if ultima.id in busy or not self.can_help(ultima):
                continue
            to_goal, _ = hunter_ticks_to(view, ultima, [goal])
            if goal in to_goal and to_goal[goal] <= HELP_MAX_TICKS:
                ticks[ultima.id] = to_goal[goal]
        helper = min(ticks, key=ticks.get) if ticks else None
        if helper is not None and helper != fight.helper:
            self.decisions.append({
                "day": view.day, "tick": view.tick, "ultima": helper, "how": "drives to help",
                "text": (f"{helper} drives to help {fight.attacked} against {fight.rival}: "
                         f"{ticks[helper]:.0f} ticks away, the nearest teammate that can come"),
            })
        fight.helper = helper
        return by_id.get(helper)

    def helper_order(self, view, fight, helper) -> dict:
        """The helper drives to the attacked Ultima, which runs toward it when it can: they meet."""
        order = self.driver.move_to(view, helper, heading_to(fight.fighters[0]))
        if order is None:
            return {}
        self.help_ticks += 1
        return {helper.id: order}

    def can_help(self, ultima) -> bool:
        return ultima.hp > FLEE_HP and ultima.ammo > 0 and not self.must_flee(ultima)

    # Decision log

    def log_hard_stop(self, view, fight, ours) -> None:
        self.decisions.append({
            "day": view.day, "tick": view.tick, "ultima": ours[0].id, "how": "fights by the default rule",
            "rival": fight.rival, "moves": {},
            "text": (f"{ours[0].id} fights {fight.rival} by the default fight rule: "
                     f"working out even one tick ahead was too much work this tick (hard stop)"),
        })

    def log(self, view, fight, ours, plan, planned_rivals, all_rivals) -> None:
        options = ", ".join(f"{'/'.join(joint)} {value:+.0f}" for joint, value in plan.option_values.items())
        chosen = " and ".join(f"{u.id} {plan.moves.get(u.id, 'hold')}" for u in ours)
        dropped = ""
        if planned_rivals != all_rivals:
            dropped = f", planned against {fight.rival} only: the full search was too much work (hard stop)"
        self.decisions.append({
            "day": view.day, "tick": view.tick, "ultima": ours[0].id, "how": "fights", "rival": fight.rival,
            "moves": dict(plan.moves), "value": plan.value, "depth": plan.depth, "nodes": plan.nodes,
            "hard stop": planned_rivals != all_rivals,
            "text": (f"{ours[0].id} fights {fight.rival}: {chosen} (expected cash of each option: {options}; "
                     f"{plan.depth} ticks ahead{dropped})"),
        })


def street_ends(view, ultima) -> list:
    """Where a route can start, with the meters to get there: the intersection it stands at, or
    either end of its street (the far one by turning around)."""
    if ultima.edge is None:
        return [(ultima.node, 0.0)]
    start, end, _ = ultima.edge
    return [(end, meters_to_heading(view, ultima)), (start, ultima.progress_m)]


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
