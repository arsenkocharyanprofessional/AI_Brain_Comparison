"""Shooting (the game rules, Ultima and Shooting).

* A shot is the Ultima's action for the tick, and it may drive on in the
  same tick (Gate B: otherwise a target escaped too easily). It needs ammo,
  a finished reload, and the target in line of fire (engine/line_of_fire.py).
* Hit chance falls in a straight line from 90 percent at 0 m to 40 percent
  at the end of the range, 75 m (straight line distance at the start of the tick).
* A hit does attacker firepower minus target armor, at least 5 (15 by default).
* After a shot the Ultima reloads: shooting on tick 10, it may shoot again on
  tick 12. It may drive or collect on tick 11.

All shots of a tick are fired from the same moment, the start of the tick,
so two Ultimas can hit each other in the same tick. Damage is applied after
every shot is rolled; then deaths and loot are settled (engine/death.py).

Every Ultima rolls its own dice (a random stream per Ultima id, seeded from
the layout), so one Ultima's shots never change another's luck, and the
same game always plays out the same way.
"""

import random

from engine import rules
from engine.death import resolve_deaths
from engine.events import log_event
from engine.geometry import distance
from engine.line_of_fire import targets_in_line_of_fire
from engine.state import GameState, Ultima

HIT_CHANCE_AT_0_M = 0.9
HIT_CHANCE_AT_RANGE = 0.4


def hit_chance(distance_m: float) -> float:
    share_of_range = distance_m / rules.SHOT_RANGE_M
    return HIT_CHANCE_AT_0_M - (HIT_CHANCE_AT_0_M - HIT_CHANCE_AT_RANGE) * share_of_range


def damage(firepower: int, armor: int) -> int:
    return max(rules.MIN_DAMAGE, firepower - armor)


def dice(state: GameState, ultima: Ultima) -> random.Random:
    if ultima.id not in state.shot_dice:
        state.shot_dice[ultima.id] = random.Random(f"shots-{state.shot_seed}-{ultima.id}")
    return state.shot_dice[ultima.id]


def check_shot(shooter: Ultima, target_id: str, targets: dict) -> None:
    """A shot that breaks the rules is a bug in a brain, so it stops the game."""
    if shooter.ammo <= 0:
        raise ValueError(f"{shooter.id} has no ammo")
    if shooter.reload_left > 0:
        raise ValueError(f"{shooter.id} is still reloading ({shooter.reload_left} ticks left)")
    if target_id not in targets[shooter.id]:
        raise ValueError(f"{shooter.id} has no line of fire to {target_id}")


def shoot_all(state: GameState, shots: dict, positions: dict) -> None:
    """Fire every shot of this tick. shots maps shooter id -> target id.

    positions: every Ultima's spot in meters at the start of the tick.
    """
    ultimas = {ultima.id: ultima for bank in state.banks for ultima in bank.ultimas}
    for ultima in ultimas.values():
        ultima.shot_by = ()
    if not shots:
        return
    targets = targets_in_line_of_fire(state, positions)

    damage_by_target = {}           # target id -> {shooter id: damage this tick}
    for shooter_id, target_id in shots.items():
        shooter, target = ultimas[shooter_id], ultimas[target_id]
        check_shot(shooter, target_id, targets)
        shooter.ammo -= 1
        shooter.reload_left = rules.RELOAD_TICKS
        target.shot_by += (shooter_id,)
        meters = distance(positions[shooter_id], positions[target_id])
        hit = dice(state, shooter).random() < hit_chance(meters)
        dealt = damage(shooter.firepower, target.armor) if hit else 0
        damage_by_target.setdefault(target_id, {})[shooter_id] = dealt
        log_event(state, "shot", shooter=shooter_id, target=target_id,
                  meters=round(meters, 1), hit=hit, damage=dealt)

    for target_id, dealt_by in damage_by_target.items():
        target = ultimas[target_id]
        target.hp = max(0, target.hp - sum(dealt_by.values()))
    resolve_deaths(state, ultimas, damage_by_target)


def reload_tick(state: GameState) -> None:
    """One tick of reloading passes for everyone (at the end of every tick)."""
    for bank in state.banks:
        for ultima in bank.ultimas:
            ultima.reload_left = max(0, ultima.reload_left - 1)
