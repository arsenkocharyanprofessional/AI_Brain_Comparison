"""Strategist: attack or avoid? A small payoff table (game theory, the game rules, Strategist).

When a loaded rival is in line of fire, the Strategist compares two rows:

                         the rival attacks anyway     the rival leaves us alone
    attack               both shoot from now on       we shoot first, it shoots back
    avoid                it shoots first, we answer   nothing happens (0)

The rival's column is a guess from our beliefs: it attacks anyway with
the chance its bank's aggression gives (brains/beliefs.py). Each cell is
the expected cash of that short fight for us. The Strategist attacks when
the attack row is worth more on average than the avoid row, so against an
aggressive bank shooting first can be right even when the fight itself
loses cash: being shot first would lose more.

Each fight is played out exactly for a few ticks (the chase length): both
sides stand at today's distance and shoot whenever their reload allows,
every shot hits or misses with the engine's chance, and the first to land
the hits it needs wins. A fight still undecided at the end counts as both
alive. The rival is assumed to have default armor, firepower and 12 ammo
(upgrades are invisible); the strength belief corrects for what that
misses: the odds of winning against losing are multiplied by
(1 - strength) / strength, so 50 percent changes nothing.

Cash in a fight, as in the Hunter's check (every tick worth 1 cash):
loot if we win, minus what we lose if we die (cargo plus the dead ticks),
minus 1 per shot, minus the ticks repairing the damage we survive.
"""

from collections import defaultdict
from dataclasses import dataclass

from brains.expected_value import hits_needed
from brains.shopping import INCOME_PER_ULTIMA_TICK
from engine import rules
from engine.shooting import damage, hit_chance


@dataclass(frozen=True)
class ShortFight:
    win: float                # we kill the rival
    lose: float               # the rival kills us
    both_die: float           # same tick: nobody loots, both cargos are lost
    our_shots: float          # expected shots we fire
    damage_taken: float       # expected HP lost to hits, counted only when we survive


@dataclass(frozen=True)
class PayoffTable:
    attack_if_they_attack: float
    attack_if_they_do_not: float
    avoid_if_they_attack: float
    aggression: float         # chance the rival attacks anyway
    strength: float           # chance a deadly fight with its bank kills ours

    @property
    def attack_value(self) -> float:
        return (self.aggression * self.attack_if_they_attack
                + (1 - self.aggression) * self.attack_if_they_do_not)

    @property
    def avoid_value(self) -> float:
        return self.aggression * self.avoid_if_they_attack     # leaving us alone is worth 0

    @property
    def attack(self) -> bool:
        return self.attack_value > self.avoid_value

    def reason(self) -> str:
        return (f"attack {self.attack_value:+.0f}, avoid {self.avoid_value:+.0f} "
                f"(it attacks anyway {self.aggression:.0%}, its strength {self.strength:.0%}; "
                f"cells {self.attack_if_they_attack:+.0f} / {self.attack_if_they_do_not:+.0f} "
                f"/ {self.avoid_if_they_attack:+.0f} / 0)")


def shoots_on(tick: int, first_tick: int, ammo: int) -> bool:
    """Does a side whose first shot is on first_tick shoot on this tick (reload 2, limited ammo)?"""
    if tick < first_tick or (tick - first_tick) % rules.RELOAD_TICKS != 0:
        return False
    return (tick - first_tick) // rules.RELOAD_TICKS < ammo


def shot_outcomes(shoots: bool, hits_left: int, hit: float) -> list[tuple[float, int]]:
    """(chance, hits still needed after this tick) for one side."""
    if not shoots:
        return [(1.0, hits_left)]
    return [(hit, hits_left - 1), (1 - hit, hits_left)]


def short_fight(our_needed: int, their_needed: int, hit: float, our_first_tick: int,
                their_first_tick: int, ticks: int, our_ammo: int, their_ammo: int,
                their_damage: int) -> tuple[ShortFight, int]:
    """Every hit and miss for `ticks` ticks, and the number of states worked out (thinking cost).

    our_needed: hits we must land to kill them; their_needed: hits they must land on us.
    A state is (hits we still need, hits they still need), with its chance.
    """
    states = {(our_needed, their_needed): 1.0}
    win = lose = both_die = our_shots = hits_taken_alive = 0.0
    nodes = 0
    for tick in range(ticks):
        we_shoot = shoots_on(tick, our_first_tick, our_ammo)
        they_shoot = shoots_on(tick, their_first_tick, their_ammo)
        next_states = defaultdict(float)
        for (ours_left, theirs_left), chance in states.items():
            nodes += 1
            if we_shoot:
                our_shots += chance
            for our_chance, ours_after in shot_outcomes(we_shoot, ours_left, hit):
                for their_chance, theirs_after in shot_outcomes(they_shoot, theirs_left, hit):
                    outcome = chance * our_chance * their_chance
                    if ours_after == 0 and theirs_after == 0:
                        both_die += outcome
                    elif ours_after == 0:
                        win += outcome
                        hits_taken_alive += outcome * (their_needed - theirs_after)
                    elif theirs_after == 0:
                        lose += outcome
                    else:
                        next_states[(ours_after, theirs_after)] += outcome
        states = next_states
    for (_, theirs_left), chance in states.items():       # undecided: both alive
        hits_taken_alive += chance * (their_needed - theirs_left)
    fight = ShortFight(win, lose, both_die, our_shots, hits_taken_alive * their_damage)
    return fight, nodes


def corrected_for_strength(fight: ShortFight, strength: float) -> ShortFight:
    """Multiply the odds of winning against losing by (1 - strength) / strength."""
    decided = fight.win + fight.lose
    if decided == 0:
        return fight
    weighted_win = fight.win * (1 - strength) / strength
    win = decided * weighted_win / (weighted_win + fight.lose)
    return ShortFight(win, decided - win, fight.both_die, fight.our_shots, fight.damage_taken)


def fight_value(fight: ShortFight, loot: float, own_loss: float) -> float:
    """Expected cash of a fight: loot if we win, minus losses, shots and repair ticks."""
    repair_ticks = fight.damage_taken / rules.REPAIR_HP_PER_TICK
    return (fight.win * loot
            - (fight.lose + fight.both_die) * own_loss
            - fight.our_shots * rules.AMMO_PRICE
            - repair_ticks * INCOME_PER_ULTIMA_TICK)


def payoff_table(ours, rival, distance_m: float, ticks: int, aggression: float, strength: float,
                 loot: float, own_loss: float) -> tuple[PayoffTable, int]:
    """The table for our Ultima (from the view) against a seen rival, and the states worked out.

    loot: what we take if we win; own_loss: what we lose if we die.
    """
    hit = hit_chance(min(distance_m, rules.SHOT_RANGE_M))
    nodes = 0

    def cell(our_first_tick: int, their_first_tick: int) -> float:
        nonlocal nodes
        fight, used = short_fight(
            our_needed=hits_needed(rival.hp, ours.firepower, rules.ARMOR),
            their_needed=hits_needed(ours.hp, rules.FIREPOWER, ours.armor),
            hit=hit, our_first_tick=our_first_tick, their_first_tick=their_first_tick, ticks=ticks,
            our_ammo=ours.ammo, their_ammo=rules.MAX_AMMO,
            their_damage=damage(rules.FIREPOWER, ours.armor))
        nodes += used
        return fight_value(corrected_for_strength(fight, strength), loot, own_loss)

    table = PayoffTable(attack_if_they_attack=cell(0, 0),     # both shoot now
                        attack_if_they_do_not=cell(0, 1),     # it shoots back one tick later
                        avoid_if_they_attack=cell(1, 0),      # we shoot back one tick later
                        aggression=aggression, strength=strength)
    return table, nodes
