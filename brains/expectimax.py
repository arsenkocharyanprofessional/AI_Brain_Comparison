"""Tactician: Expectimax over a fight (the game rules, Tactician).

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
Hard stop (step 8.1, Arsen): with 2 own fighters against 2 rivals one leaf
score costs about 10000 standing fight states, so the node limit alone did
not bound the time (one decision took about 40 minutes). The states worked
out for the leaves are counted too (LEAF_STATE_LIMIT per decision, about 8
seconds), at every depth. Counted, not timed, so the same game always plays
the same way on any computer. If not even one tick ahead finished, plan()
returns None and the brain decides what to do instead (brains/tactician.py).
Measured on a fresh cache: 2 against 1 needs about 30000 states for one
tick ahead and 220000 for two; 2 against 2 needs 1.8 million for one.

Rival upgrades, reload and ammo are invisible; the brain passes its best
guesses (default stats, ready to shoot unless it just shot).
"""

import itertools
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import NamedTuple

from brains.expected_value import hits_needed
from brains.fighting import FLEE_HP
from brains.payoffs import short_fight
from brains.shopping import INCOME_PER_ULTIMA_TICK
from engine import rules
from engine.shooting import damage, hit_chance

MOVES = ("toward", "hold", "away")
RIVAL_USUAL_MOVE_CHANCE = 0.8     # the rest is split evenly over the other two moves
MAX_DEPTH = 4                     # ticks ahead
NODE_LIMIT = 20000                # per decision; to settle with the thinking limit of every brain
LEAF_STATE_LIMIT = 300_000        # standing fight states worked out per decision (about 8 s); the hard stop
LEAF_CACHE_SIZE = 500_000         # leaf scores kept between decisions of one brain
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


class OutOfLeafStates(OutOfNodes):
    """The hard stop: too much work scoring leaves. Unlike the node limit it also stops the first tick ahead."""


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

def volley_outcomes(fighters) -> list[tuple[float, tuple, float]]:
    """Every way this tick's shots can land: (chance, fighters after the shots, cash gained).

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
                                 ammo=fighter.ammo - shot,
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
    """Only what matters once nobody moves, so equal positions share one cached score."""
    return fighter._replace(x=round(fighter.x / LEAF_GRID_M) * LEAF_GRID_M,
                            speed=0.0, last_move="hold", home_m=None)


def stand_and_shoot(fighters, leaves=None) -> float:
    """Expected cash of the rest of the fight if nobody moves again and everyone shoots when ready.

    leaves: the LeafScores that counts and keeps the work (a fresh one without a limit if None).
    """
    if leaves is None:
        leaves = LeafScores()
    still = [standing_still(f) for f in fighters]
    active = [f for f in still if f.fighting]
    if len(active) == 2 and active[0].ours != active[1].ours:
        return _one_against_one(still, active)
    fixed = tuple((f.ours, f.x, f.firepower, f.armor, f.at_stake, f.start_hp, f.safe) for f in still)
    return leaves.score(fixed, tuple((f.hp, f.ammo, f.reload_left) for f in still))


def _one_against_one(still, active) -> float:
    """The common case, worked out fast as the Strategist's short fight (exact, same rules).

    With one fighter on each side and nobody moving, who shoots on which
    tick is fixed (first when its reload allows, then every 2 ticks until
    its ammo is gone), so only the hits still needed change.
    """
    ours, rival = active if active[0].ours else active[::-1]
    lost_by_others = sum(f.start_hp - f.hp for f in still if f.ours and f.alive and f is not ours)
    if distance_m(ours, rival) > rules.SHOT_RANGE_M:
        return -repair_cost(still)
    fight = _short_fight(hits_needed(rival.hp, ours.firepower, rival.armor),
                         hits_needed(ours.hp, rival.firepower, ours.armor),
                         hit_chance(distance_m(ours, rival)), ours.reload_left, rival.reload_left,
                         ours.ammo, rival.ammo, damage(rival.firepower, ours.armor))
    survives = 1 - fight.lose - fight.both_die
    lost_hp = survives * (ours.start_hp - ours.hp) + fight.damage_taken + lost_by_others
    return (fight.win * rival.at_stake - (fight.lose + fight.both_die) * ours.at_stake
            - fight.our_shots * rules.AMMO_PRICE - lost_hp / rules.REPAIR_HP_PER_TICK * INCOME_PER_ULTIMA_TICK)


@lru_cache(maxsize=100_000)
def _short_fight(our_needed, their_needed, hit, our_first, their_first, our_ammo, their_ammo, their_damage):
    ticks = rules.RELOAD_TICKS * max(our_ammo, their_ammo) + 2       # past the last possible shot
    fight, _ = short_fight(our_needed, their_needed, hit, our_first, their_first, ticks,
                           our_ammo, their_ammo, their_damage)
    return fight


class _StandingFight(NamedTuple):
    """What stays the same while nobody moves: who can reach whom, hit chances and damage."""
    ours: tuple
    at_stake: tuple
    start_hp: tuple
    can_fight: tuple              # not in a safe zone
    distance: tuple               # distance[i][j] in meters
    reach: tuple                  # reach[i][j]: within range (if both alive)
    hit: tuple                    # hit[i][j]: chance a shot of i hits j
    damage: tuple                 # damage[i][j]: what a hit of i does to j


@lru_cache(maxsize=10_000)
def _standing_fight(fixed) -> _StandingFight:
    n = range(len(fixed))
    gap = tuple(tuple(abs(fixed[i][1] - fixed[j][1]) for j in n) for i in n)
    return _StandingFight(
        ours=tuple(f[0] for f in fixed), at_stake=tuple(f[4] for f in fixed),
        start_hp=tuple(f[5] for f in fixed), can_fight=tuple(not f[6] for f in fixed), distance=gap,
        reach=tuple(tuple(gap[i][j] <= rules.SHOT_RANGE_M for j in n) for i in n),
        hit=tuple(tuple(hit_chance(gap[i][j]) for j in n) for i in n),
        damage=tuple(tuple(damage(fixed[i][2], fixed[j][3]) for j in n) for i in n))


def _volleys(fight: _StandingFight, state) -> list[tuple[float, tuple, float]]:
    """volley_outcomes for a standing fight, on (hp, ammo, reload_left) per fighter: same rules, fast."""
    n = range(len(state))
    fighting = [state[i][0] > 0 and fight.can_fight[i] for i in n]
    shots = []
    for i in n:
        _, ammo, reload_left = state[i]
        if not fighting[i] or ammo == 0 or reload_left > 0:
            continue
        reachable = [j for j in n if fighting[j] and fight.ours[j] != fight.ours[i] and fight.reach[i][j]]
        if reachable:
            if fight.ours[i]:      # the rival with the least HP, then the nearest (target_of)
                target = min(reachable, key=lambda j: (state[j][0], fight.distance[i][j]))
            else:
                target = reachable[0]
            shots.append((i, target))
    fired = {i for i, _ in shots}
    ammo_cost = rules.AMMO_PRICE * sum(1 for i, _ in shots if fight.ours[i])
    outcomes = []
    for hits in itertools.product((True, False), repeat=len(shots)):
        chance = 1.0
        taken = [0] * len(state)
        hit_by = {}
        for (i, j), hit in zip(shots, hits):
            chance *= fight.hit[i][j] if hit else 1 - fight.hit[i][j]
            if hit:
                taken[j] += fight.damage[i][j]
                hit_by.setdefault(j, []).append(i)
        after = tuple((max(0, hp - taken[i]), ammo - (i in fired),
                       rules.RELOAD_TICKS if i in fired else reload_left)
                      for i, (hp, ammo, reload_left) in enumerate(state))
        cash = -ammo_cost
        for i in n:
            if after[i][0] > 0 or state[i][0] == 0:
                continue                        # still alive, or dead before this tick
            if fight.ours[i]:
                cash -= fight.at_stake[i]
            elif any(after[shooter][0] > 0 for shooter in hit_by[i]):
                cash += fight.at_stake[i]       # a killer that dies in the same tick loots nothing
        outcomes.append((chance, after, cash))
    return outcomes


def _over(fight: _StandingFight, state) -> bool:
    """fight_over: no own fighter within range of a living rival."""
    fighting = [hp > 0 and can for (hp, _, _), can in zip(state, fight.can_fight)]
    n = range(len(state))
    return not any(fighting[i] and fighting[j] and fight.reach[i][j]
                   for i in n if fight.ours[i] for j in n if not fight.ours[j])


def _repair(fight: _StandingFight, state) -> float:
    lost_hp = sum(start - hp for (hp, _, _), start, ours in zip(state, fight.start_hp, fight.ours)
                  if ours and hp > 0)
    return lost_hp / rules.REPAIR_HP_PER_TICK * INCOME_PER_ULTIMA_TICK


def _tick_on(state) -> tuple:
    return tuple((hp, ammo, max(0, reload_left - 1)) for hp, ammo, reload_left in state)


class LeafScores:
    """stand_and_shoot for 3 or more fighters: exact, counted and kept for reuse.

    The cache belongs to one brain (not to the whole program), so the count
    of new states depends only on that brain's own game: the hard stop then
    triggers at the same moment however many games one process plays.
    """

    def __init__(self):
        self.cache = {}
        self.states = 0               # new states worked out since the count was last reset
        self.limit = None             # None: no hard stop

    def score(self, fixed, state) -> float:
        key = (fixed, state)
        if key in self.cache:
            return self.cache[key]
        self.states += 1
        if self.limit is not None and self.states > self.limit:
            raise OutOfLeafStates
        if len(self.cache) >= LEAF_CACHE_SIZE:
            self.cache.clear()
        value = self.work_out(fixed, state)
        self.cache[key] = value
        return value

    def work_out(self, fixed, state) -> float:
        """Exact over cycles of 2 ticks (the reload), in which every fighter shoots once.

        Works on plain numbers (what can change while nobody moves: HP, ammo,
        reload), not on Fighters, because it is the search's hottest spot.
        Ammo is counted down: with seven hits to kill, 12 shots often run out
        (at 65 m about one duel in two ends with nobody dead). A cycle where
        nobody can shoot leads back to the same position: the fight is over.
        """
        fight = _standing_fight(fixed)
        if _over(fight, state):
            return -_repair(fight, state)
        all_miss_chance = 0.0
        all_miss_cash = 0.0
        other_outcomes = 0.0
        for chance_1, after_1, cash_1 in _volleys(fight, state):
            for chance_2, after_2, cash_2 in _volleys(fight, _tick_on(after_1)):
                chance = chance_1 * chance_2
                cycle_end = _tick_on(after_2)
                if cycle_end == state:
                    all_miss_chance += chance
                    all_miss_cash += chance * (cash_1 + cash_2)
                else:
                    other_outcomes += chance * (cash_1 + cash_2 + self.score(fixed, cycle_end))
        if all_miss_chance > 1 - 1e-12:
            return -_repair(fight, state)       # nobody can hit anyone: the fight is over
        return (other_outcomes + all_miss_cash) / (1 - all_miss_chance)


# The search

class Expectimax:
    def __init__(self, node_limit: int = NODE_LIMIT, max_depth: int = MAX_DEPTH,
                 leaf_state_limit: int = LEAF_STATE_LIMIT):
        self.node_limit = node_limit
        self.max_depth = max_depth
        self.nodes = 0
        self.limit_on = False
        self.leaves = LeafScores()
        self.leaves.limit = leaf_state_limit
        self.leaf_states = 0          # all decisions together (thinking cost)
        self.hard_stops = 0           # decisions where the hard stop cut the search

    def plan(self, fighters) -> Plan | None:
        """The best moves for our fighters now, searched as deep as the limits allow.

        None when the hard stop came before even one tick ahead was searched.
        """
        fighters = tuple(fighters)
        best = None
        self.nodes = 0
        self.leaves.states = 0
        try:
            best = self.deepest_plan(fighters)
        finally:
            self.leaf_states += self.leaves.states
        if best is None:
            return None
        return replace(best, nodes=self.nodes)

    def deepest_plan(self, fighters) -> Plan | None:
        best = None
        for depth in range(1, self.max_depth + 1):
            self.limit_on = depth > 1          # one tick ahead is always searched
            try:
                option_values = self.root_values(fighters, depth)
            except OutOfLeafStates:
                self.hard_stops += 1
                break
            except OutOfNodes:
                break
            best_move = max(option_values, key=option_values.get)
            best = Plan(as_orders(fighters, best_move), option_values[best_move],
                        option_values, depth, self.nodes)
        return best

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
            return stand_and_shoot(fighters, self.leaves)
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
