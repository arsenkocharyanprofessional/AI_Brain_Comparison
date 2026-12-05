"""Hunter: is an attack worth it? (expected value check, the game rules, Hunter)

Attack only when expected gain beats expected cost:
* gain = chance to win x the loot (60 percent of the rival's guessed cash,
  capped by our free cargo space),
* cost = ammo used (1 cash per shot)
       + chance to lose x (our own cargo, which is lost, plus the ticks dead)
       + the ticks spent repairing the expected damage and driving to the fight.
Ticks are valued at what an Ultima brings home per tick of work
(INCOME_PER_ULTIMA_TICK, the same value the buy rule uses).

Chance to win: the duel model. We shoot first; the rival notices the shot
and shoots back one tick later (the default fight rule), so with a 2 tick
reload the shots alternate: ours, theirs, ours, theirs... Each shot hits
with the chance for the current distance, and the first side to land the
hits it needs wins. Whoever runs out of ammo first can no longer win.
Because shots alternate, both cannot die in the same tick in this model.

Things the model does not see, all left for the measuring step to judge:
the distance changes as both drive, the rival may flee at 40 HP and get
out of range, and teammates may join. Rival upgrades are invisible to us,
so the rival is assumed to have the default armor, firepower and ammo.
"""

import math
from dataclasses import dataclass

from brains.interception import CARGO_GUESS
from brains.shopping import INCOME_PER_ULTIMA_TICK
from engine import rules
from engine.shooting import damage, hit_chance


@dataclass(frozen=True)
class Duel:
    win: float                # we kill the rival
    lose: float               # the rival kills us
    draw: float               # both still alive when the ammo runs out
    our_shots: float          # expected shots we fire
    damage_taken: float       # expected HP lost to hits we survive (to repair)


@dataclass(frozen=True)
class AttackCheck:
    duel: Duel
    loot: float               # what we take if we win
    gain: float
    cost: float
    attack: bool

    def reason(self) -> str:
        return (f"win chance {self.duel.win:.0%}, expected gain {self.gain:.0f}, "
                f"expected cost {self.cost:.0f}")


def hits_needed(hp: int, firepower: int, armor: int) -> int:
    return math.ceil(hp / damage(firepower, armor))


def chance_of_fewer_hits(needed: int, shots: int, hit: float) -> float:
    """Chance of fewer than needed hits in this many shots (binomial)."""
    return sum(math.comb(shots, k) * hit**k * (1 - hit)**(shots - k)
               for k in range(min(needed, shots + 1)))


def chance_last_hit_on_shot(needed: int, shot: int, hit: float) -> float:
    """Chance that shot number `shot` lands exactly the needed'th hit (negative binomial)."""
    if shot < needed:
        return 0.0
    return math.comb(shot - 1, needed - 1) * hit**needed * (1 - hit)**(shot - needed)


def binomial(hits: int, shots: int, hit: float) -> float:
    return math.comb(shots, hits) * hit**hits * (1 - hit)**(shots - hits)


def duel_odds(our_needed: int, their_needed: int, our_hit: float, their_hit: float,
              our_ammo: int, their_ammo: int, their_damage: int) -> Duel:
    """The alternating duel: our shot k comes just before their shot k.

    our_needed: hits we must land to kill them; their_needed: hits they must land on us.
    """
    win = lose = our_shots = 0.0
    hits_taken_alive = 0.0          # expected hits on us, counted only when we survive
    for shot in range(1, max(our_ammo, their_ammo) + 1):
        if shot <= our_ammo:
            # Our shot number `shot` is fired if neither side has won yet.
            their_shots_before = min(shot - 1, their_ammo)
            fight_on = (chance_of_fewer_hits(our_needed, shot - 1, our_hit)
                        * chance_of_fewer_hits(their_needed, their_shots_before, their_hit))
            our_shots += fight_on
            win_now = chance_last_hit_on_shot(our_needed, shot, our_hit)
            win += win_now * chance_of_fewer_hits(their_needed, their_shots_before, their_hit)
            hits_taken_alive += win_now * sum(
                hits * binomial(hits, their_shots_before, their_hit) for hits in range(their_needed))
        if shot <= their_ammo:
            # Their shot number `shot` kills us if it is their last needed hit.
            our_shots_before = min(shot, our_ammo)
            lose += (chance_last_hit_on_shot(their_needed, shot, their_hit)
                     * chance_of_fewer_hits(our_needed, our_shots_before, our_hit))
    draw = 1 - win - lose
    # A draw: both out of ammo with nobody dead, so we took fewer than needed hits.
    hits_in_draw = sum(hits * binomial(hits, their_ammo, their_hit) for hits in range(their_needed))
    hits_taken_alive += chance_of_fewer_hits(our_needed, our_ammo, our_hit) * hits_in_draw
    return Duel(win, lose, draw, our_shots, hits_taken_alive * their_damage)


def duel_against(ours, rival, distance_m: float, shots_each: int | None = None) -> Duel:
    """Our Ultima (an own Ultima from the view) against a seen rival, at this distance.

    shots_each: when set, each side fires at most this many shots (an
    Ultima that does not chase only gets the shots of a drive past).
    """
    hit = hit_chance(min(distance_m, rules.SHOT_RANGE_M))
    their_damage = damage(rules.FIREPOWER, ours.armor)
    return duel_odds(
        our_needed=hits_needed(rival.hp, ours.firepower, rules.ARMOR),
        their_needed=hits_needed(ours.hp, rules.FIREPOWER, ours.armor),
        our_hit=hit, their_hit=hit,
        our_ammo=ours.ammo if shots_each is None else min(ours.ammo, shots_each),
        their_ammo=rules.MAX_AMMO if shots_each is None else min(rules.MAX_AMMO, shots_each),
        their_damage=their_damage)


def expected_loot(ours, rival) -> float:
    free_space = ours.cargo_capacity - ours.cargo
    return min(rules.LOOT_SHARE * CARGO_GUESS[rival.cargo_label], free_space)


def attack_check(ours, rival, distance_m: float, ticks_to_fight: float = 0.0,
                 margin: float = 1.0, shots_each: int | None = None) -> AttackCheck:
    """Expected gain against expected cost; attack when gain > margin x cost.

    ticks_to_fight: driving time to the meeting point (0 when already in line of fire).
    margin: 1 for the hunter; collectors ask for more (a very good chance only).
    shots_each: the shots each side gets, when we will not chase (collectors).
    """
    duel = duel_against(ours, rival, distance_m, shots_each)
    loot = expected_loot(ours, rival)
    gain = duel.win * loot
    ammo_cost = duel.our_shots * rules.AMMO_PRICE
    losing_cost = duel.lose * (ours.cargo + rules.RESPAWN_TICKS * INCOME_PER_ULTIMA_TICK)
    repair_ticks = duel.damage_taken / rules.REPAIR_HP_PER_TICK
    time_cost = (repair_ticks + ticks_to_fight) * INCOME_PER_ULTIMA_TICK
    cost = ammo_cost + losing_cost + time_cost
    return AttackCheck(duel, loot, gain, cost, attack=gain > margin * cost)
