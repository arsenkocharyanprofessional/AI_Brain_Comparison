"""Tactician: Expectimax over a fight (CLAUDE.md, Tactician).

The search works on a simple picture of the fight, not on the road map:
every fighter stands on one straight line (fights happen along a street,
since line of fire is along a street), with its HP, ammo, reload, speed
and what is at stake if it dies. Each tick:

1. Our decision (max node): every own fighter drives toward its target,
   holds, or drives away. It always shoots when it can: a shot costs only
   1 cash, and holding fire buys nothing here, because the rival shoots
   anyway.
2. The rival's move (chance node): it follows the default fight rule most
   of the time (RIVAL_USUAL_MOVE_CHANCE): below the flee level it drives
   away, otherwise it keeps doing what it did last tick (chasing, holding
   or driving on). Each other move gets an equal small chance.
3. The shots (chance node): every ready fighter with a target within
   range shoots, and each shot hits or misses with the chance for its
   distance. Shots come first, from where everyone stood at the start of
   the tick, as in the engine; then everyone drives.

Positions are scored in cash, as the Hunter's expected value check does:
+ the loot for every rival we kill, minus what we lose for every own
fighter that dies (its cargo plus the ticks dead), minus 1 per shot, minus
the ticks repairing the damage our survivors took. An own fighter that
drives into its vault's safe zone is out of the fight. The fight is over
when no own fighter is within range of a living rival.

After the last searched tick the rest of the fight is scored as if
everyone stood still and shot whenever ready (stand_and_shoot, exact).

Thinking limit: every searched position counts as one node. The search
goes one tick deeper at a time (iterative deepening) and keeps the answer
of the deepest search that finished within the node limit.

Rival upgrades, reload and ammo are invisible; the brain passes its best
guesses (default stats, ready to shoot unless it just shot).
"""

import itertools
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import NamedTuple

from brains.fighting import FLEE_HP
from brains.shopping import INCOME_PER_ULTIMA_TICK
from engine import rules
from engine.shooting import damage, hit_chance

MOVES = ("toward", "hold", "away")
RIVAL_USUAL_MOVE_CHANCE = 0.8     # the rest is split evenly over the other two moves
MAX_DEPTH = 4                     # ticks ahead
NODE_LIMIT = 20000                # per decision; to settle with the thinking limit of every brain
LEAF_GRID_M = 5                   # positions rounded to this at the leaves, so their scores can be reused


class Fighter(NamedTuple):
    """One Ultima in the fight (a NamedTuple: copied millions of times, so it must be cheap)."""
    id: str
    ours: bool
    x: float                      # position on the line, in meters
    hp: int
    ammo: int
    reload_left: int              # ticks before it may shoot (0 = ready)
    speed: float                  # meters per tick with its cargo
    firepower: int
    armor: int
    at_stake: float               # ours: what we lose if it dies; a rival: the loot if we kill it
    start_hp: int                 # HP when the search started (repairs are counted from here)
    last_move: str = "hold"       # a rival's move last tick
    home_m: float | None = None   # ours: meters driving away until its vault's safe zone (None: away is not home)
    safe: bool = False            # ours, in its safe zone: out of the fight

    @property
    def alive(self) -> bool:
        return self.hp > 0

    @property
    def fighting(self) -> bool:
        return self.alive and not self.safe


@dataclass(frozen=True)
class Plan:
    moves: dict                   # own fighter id -> "toward", "hold" or "away"
    value: float                  # expected cash of the best moves
    option_values: dict           # every joint move (tuple of moves, own fighters in order) -> expected cash
    depth: int                    # ticks searched
    nodes: int                    # positions searched, every depth included


class OutOfNodes(Exception):
    pass


# Who shoots whom

def distance_m(a: Fighter, b: Fighter) -> float:
    return abs(a.x - b.x)


def in_range(a: Fighter, b: Fighter) -> bool:
    return a.fighting and b.fighting and distance_m(a, b) <= rules.SHOT_RANGE_M


def target_of(fighter: Fighter, fighters) -> Fighter | None:
    """The other side's fighter this one aims at (and drives toward or away from).

    Ours focus on the rival in range with the least HP (fewest hits to
    kill). A rival keeps on the first own fighter in range, the one it
    attacked (the brain lists it first). With nobody in range: the nearest.
    """
    others = [f for f in fighters if f.ours != fighter.ours and f.fighting]
    if not others:
        return None
    reachable = [f for f in others if in_range(fighter, f)]
    if not reachable:
        return min(others, key=lambda f: distance_m(fighter, f))
    if fighter.ours:
        return min(reachable, key=lambda f: (f.hp, distance_m(fighter, f)))
    return reachable[0]


def shots_this_tick(fighters) -> list[tuple[Fighter, Fighter]]:
    shots = []
    for shooter in fighters:
        if not shooter.fighting or shooter.ammo == 0 or shooter.reload_left > 0:
            continue
        target = target_of(shooter, fighters)
        if target is not None and in_range(shooter, target):
            shots.append((shooter, target))
    return shots


def fight_over(fighters) -> bool:
    ours = [f for f in fighters if f.ours]
    theirs = [f for f in fighters if not f.ours]
    return not any(in_range(own, rival) for own in ours for rival in theirs)


# One tick: shots, then driving, then reloading

def volley_outcomes(fighters, count_ammo: bool = True) -> list[tuple[float, tuple, float]]:
    """Every way this tick's shots can land: (chance, fighters after the shots, cash gained).

    count_ammo: False keeps every fighter's ammo as it is (stand_and_shoot's shortcut).

    Deaths follow the engine: a dead rival's loot goes to us only if one of
    our Ultimas that hit it is still alive (a killer that dies loots nothing).
    shortcut: with several own shooters, any surviving one that hit counts
    as the looter (the engine picks the top damage dealer).
    """
    shots = shots_this_tick(fighters)
    by_id = {f.id: f for f in fighters}
    fired = {shooter.id for shooter, _ in shots}
    ammo_cost = rules.AMMO_PRICE * sum(1 for shooter, _ in shots if shooter.ours)
    outcomes = []
    for hits in itertools.product((True, False), repeat=len(shots)):
        chance = 1.0
        damage_taken = {}
        hit_by = {}
        for (shooter, target), hit in zip(shots, hits):
            hit_odds = hit_chance(distance_m(shooter, target))
            chance *= hit_odds if hit else 1 - hit_odds
            if hit:
                damage_taken[target.id] = damage_taken.get(target.id, 0) + damage(shooter.firepower, target.armor)
                hit_by.setdefault(target.id, []).append(shooter.id)
        after = []
        for fighter in fighters:
            new_hp = max(0, fighter.hp - damage_taken.get(fighter.id, 0))
            shot = fighter.id in fired
            after.append(fighter._replace(hp=new_hp,
                                 ammo=fighter.ammo - (shot and count_ammo),
                                 reload_left=rules.RELOAD_TICKS if shot else fighter.reload_left))
        survivors = {f.id for f in after if f.alive}
        cash = -ammo_cost
        for fighter in after:
            if fighter.alive or not by_id[fighter.id].alive:
                continue                        # still alive, or dead before this tick
            if fighter.ours:
                cash -= fighter.at_stake
            elif any(shooter in survivors for shooter in hit_by[fighter.id]):
                cash += fighter.at_stake
        outcomes.append((chance, tuple(after), cash))
    return outcomes


def drive(fighter: Fighter, move: str, fighters) -> Fighter:
    """Where this fighter is after its move (from everyone's start of tick spot)."""
    target = target_of(fighter, fighters)
    if not fighter.fighting or target is None or move == "hold":
        return fighter
    gap = target.x - fighter.x
    if gap == 0:
        direction = -1 if fighter.ours else 1     # side by side: ours sit on the minus side of the line
    else:
        direction = 1 if gap > 0 else -1
    if move == "toward":
        step = min(fighter.speed, abs(gap))       # it stops where the target was
        return fighter._replace(x=fighter.x + direction * step)
    moved = fighter._replace(x=fighter.x - direction * fighter.speed)
    if fighter.home_m is None:
        return moved
    home_left = fighter.home_m - fighter.speed
    return moved._replace(home_m=home_left, safe=home_left <= 0)


def end_of_tick(fighters) -> tuple:
    return tuple(f._replace(reload_left=max(0, f.reload_left - 1)) for f in fighters)


def play_tick(start, after_shots, moves: dict) -> tuple:
    """Everyone still alive drives, deciding from the start of the tick."""
    moved = {f.id: drive(f, moves.get(f.id, "hold"), start) for f in start}
    driven = []
    for fighter in after_shots:
        if fighter.alive:
            spot = moved[fighter.id]
            fighter = fighter._replace(x=spot.x, home_m=spot.home_m, safe=spot.safe)
        driven.append(fighter)
    return end_of_tick(driven)


def rival_move_chances(fighter: Fighter) -> dict:
    """The rival's next move under the default fight rule, with a small chance of anything else."""
    usual = "away" if fighter.hp <= FLEE_HP or fighter.ammo == 0 else fighter.last_move
    other_chance = (1 - RIVAL_USUAL_MOVE_CHANCE) / (len(MOVES) - 1)
    return {move: RIVAL_USUAL_MOVE_CHANCE if move == usual else other_chance for move in MOVES}


def rival_joint_moves(fighters) -> list[tuple[float, dict]]:
    rivals = [f for f in fighters if not f.ours and f.fighting]
    per_rival = [rival_move_chances(rival) for rival in rivals]
    joint = []
    for combo in itertools.product(*(chances.items() for chances in per_rival)):
        chance = 1.0
        for _, move_chance in combo:
            chance *= move_chance
        joint.append((chance, {rival.id: move for rival, (move, _) in zip(rivals, combo)}))
    return joint


def own_joint_moves(fighters) -> list[tuple]:
    """Every combination of moves for our fighters still in the fight (in their order)."""
    active = [f for f in fighters if f.ours and f.fighting]
    return list(itertools.product(MOVES, repeat=len(active)))


def as_orders(fighters, joint_move: tuple) -> dict:
    active = [f for f in fighters if f.ours and f.fighting]
    return {fighter.id: move for fighter, move in zip(active, joint_move)}


# Scores

def repair_cost(fighters) -> float:
    """Ticks our survivors spend at the vault repairing what they lost in this fight."""
    lost_hp = sum(f.start_hp - f.hp for f in fighters if f.ours and f.alive)
    return lost_hp / rules.REPAIR_HP_PER_TICK * INCOME_PER_ULTIMA_TICK


def standing_still(fighter: Fighter) -> Fighter:
    """Only what matters once nobody moves, so equal positions share one cached score.

    Ammo is kept only as "some" or "none" (see the shortcut in _stand_and_shoot).
    """
    return fighter._replace(x=round(fighter.x / LEAF_GRID_M) * LEAF_GRID_M, ammo=min(fighter.ammo, 1),
                            speed=0.0, last_move="hold", home_m=None)


def stand_and_shoot(fighters) -> float:
    """Expected cash of the rest of the fight if nobody moves again and everyone shoots when ready."""
    return _stand_and_shoot(tuple(standing_still(f) for f in fighters))


@lru_cache(maxsize=200_000)
def _stand_and_shoot(fighters) -> float:
    """Exact over cycles of 2 ticks (the reload), in which every fighter shoots once.

    A cycle where every shot misses leads back to the same position, so the
    value V solves V = sum over the other outcomes + P(all miss) x (ammo + V).
    shortcut: ammo is not counted down here (only a fighter at 0 cannot
    shoot); fights rarely last 12 shots, and a fighter low on ammo is
    judged a little too strong.
    """
    if fight_over(fighters):
        return -repair_cost(fighters)
    all_miss_chance = 0.0
    all_miss_cash = 0.0
    other_outcomes = 0.0
    for chance_1, after_1, cash_1 in volley_outcomes(fighters, count_ammo=False):
        middle = end_of_tick(after_1)
        for chance_2, after_2, cash_2 in volley_outcomes(middle, count_ammo=False):
            chance = chance_1 * chance_2
            cycle_end = end_of_tick(after_2)
            if cycle_end == fighters:
                all_miss_chance += chance
                all_miss_cash += chance * (cash_1 + cash_2)
            else:
                other_outcomes += chance * (cash_1 + cash_2 + _stand_and_shoot(cycle_end))
    if all_miss_chance > 1 - 1e-12:
        return -repair_cost(fighters)       # nobody can hit anyone: the fight is over
    return (other_outcomes + all_miss_cash) / (1 - all_miss_chance)


# The search

class Expectimax:
    def __init__(self, node_limit: int = NODE_LIMIT, max_depth: int = MAX_DEPTH):
        self.node_limit = node_limit
        self.max_depth = max_depth
        self.nodes = 0
        self.limit_on = False

    def plan(self, fighters) -> Plan:
        """The best moves for our fighters now, searched as deep as the node limit allows."""
        fighters = tuple(fighters)
        best = None
        self.nodes = 0
        for depth in range(1, self.max_depth + 1):
            self.limit_on = depth > 1          # one tick ahead is always searched
            try:
                option_values = self.root_values(fighters, depth)
            except OutOfNodes:
                break
            best_move = max(option_values, key=option_values.get)
            best = Plan(as_orders(fighters, best_move), option_values[best_move],
                        option_values, depth, self.nodes)
        return replace(best, nodes=self.nodes)

    def root_values(self, fighters, depth: int) -> dict:
        self.count_node()
        return {joint: self.expected(fighters, as_orders(fighters, joint), depth)
                for joint in own_joint_moves(fighters)}

    def count_node(self) -> None:
        self.nodes += 1
        if self.limit_on and self.nodes > self.node_limit:
            raise OutOfNodes

    def value(self, fighters, depth: int) -> float:
        """Max node: the best expected cash from this position on."""
        self.count_node()
        if fight_over(fighters):
            return -repair_cost(fighters)
        if depth == 0:
            return stand_and_shoot(fighters)
        return max(self.expected(fighters, as_orders(fighters, joint), depth)
                   for joint in own_joint_moves(fighters))

    def expected(self, fighters, our_moves: dict, depth: int) -> float:
        """Chance nodes: the average over the rival's moves and over every shot hitting or missing."""
        total = 0.0
        rival_moves = rival_joint_moves(fighters)
        for shot_chance, after_shots, cash in volley_outcomes(fighters):
            for move_chance, their_moves in rival_moves:
                nxt = play_tick(fighters, after_shots, {**our_moves, **their_moves})
                total += shot_chance * move_chance * (cash + self.value(nxt, depth - 1))
        return total
