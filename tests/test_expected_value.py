"""Hunter part 2 check: the expected value attack check and its duel model."""

import random
from types import SimpleNamespace

import pytest

from brains.expected_value import attack_check, duel_odds, hits_needed
from engine import rules
from engine.actions import Shoot
from engine.game import play_tick
from engine.shooting import hit_chance
from engine.state import create_state_from_file
from tests.test_line_of_fire import on_street, straight_streets
from tests.test_shooting import restart


def test_hits_needed():
    assert hits_needed(100, 35, 5) == 4         # 30 damage: 100, 70, 40, 10, 0
    assert hits_needed(100, 40, 5) == 3         # firepower tier 1: 35 damage
    assert hits_needed(40, 35, 5) == 2
    assert hits_needed(10, 35, 5) == 1


def test_one_shot_each_by_hand():
    # We hit half the time and win; if we miss, they hit half the time and win.
    duel = duel_odds(1, 1, 0.5, 0.5, 1, 1, their_damage=30)
    assert (duel.win, duel.lose, duel.draw) == pytest.approx((0.5, 0.25, 0.25))
    assert duel.our_shots == pytest.approx(1)
    assert duel.damage_taken == 0               # their only hit kills us


def test_sure_hit_first_shot_always_wins():
    duel = duel_odds(1, 1, 1.0, 1.0, 12, 12, their_damage=30)
    assert (duel.win, duel.lose, duel.our_shots) == pytest.approx((1, 0, 1))


def brute_force(our_needed, their_needed, our_hit, their_hit, our_ammo, their_ammo, their_damage):
    """Every possible sequence of shots, followed to the end (no formulas)."""
    totals = {"win": 0.0, "lose": 0.0, "draw": 0.0, "shots": 0.0, "damage": 0.0}

    def play(chance, our_hits, their_hits, our_left, their_left, shots_fired, our_turn):
        if our_hits == our_needed:
            totals["win"] += chance
            totals["damage"] += chance * their_hits * their_damage
            totals["shots"] += chance * shots_fired
            return
        if their_hits == their_needed:
            totals["lose"] += chance
            totals["shots"] += chance * shots_fired
            return
        if our_left == 0 and their_left == 0:
            totals["draw"] += chance
            totals["damage"] += chance * their_hits * their_damage
            totals["shots"] += chance * shots_fired
            return
        if our_turn:
            if our_left == 0:
                play(chance, our_hits, their_hits, 0, their_left, shots_fired, False)
                return
            play(chance * our_hit, our_hits + 1, their_hits, our_left - 1, their_left, shots_fired + 1, False)
            play(chance * (1 - our_hit), our_hits, their_hits, our_left - 1, their_left, shots_fired + 1, False)
        else:
            if their_left == 0:
                play(chance, our_hits, their_hits, our_left, 0, shots_fired, True)
                return
            play(chance * their_hit, our_hits, their_hits + 1, our_left, their_left - 1, shots_fired, True)
            play(chance * (1 - their_hit), our_hits, their_hits, our_left, their_left - 1, shots_fired, True)

    play(1.0, 0, 0, our_ammo, their_ammo, 0, True)
    return totals


def test_matches_brute_force_on_random_duels():
    rng = random.Random(5)
    for _ in range(300):
        args = (rng.randint(1, 4), rng.randint(1, 4), rng.uniform(0.4, 0.9), rng.uniform(0.4, 0.9),
                rng.randint(0, 8), rng.randint(0, 8), 30)
        duel = duel_odds(*args)
        expected = brute_force(*args)
        assert duel.win == pytest.approx(expected["win"], abs=1e-9)
        assert duel.lose == pytest.approx(expected["lose"], abs=1e-9)
        assert duel.draw == pytest.approx(expected["draw"], abs=1e-9)
        assert duel.our_shots == pytest.approx(expected["shots"], abs=1e-9)
        assert duel.damage_taken == pytest.approx(expected["damage"], abs=1e-9)


# The attack decision

def ultima(hp=100, cargo=0.0, ammo=12, firepower=rules.FIREPOWER):
    return SimpleNamespace(hp=hp, cargo=cargo, ammo=ammo, firepower=firepower, armor=rules.ARMOR,
                           cargo_capacity=rules.CARGO_CAPACITY)


def rival(cargo_label="heavy", hp=100):
    return SimpleNamespace(hp=hp, cargo_label=cargo_label)


def test_never_attacks_an_empty_rival():
    check = attack_check(ultima(), rival("empty"), 25)
    assert check.gain == 0 and not check.attack


def test_attacks_a_heavy_rival_at_full_health():
    check = attack_check(ultima(), rival("heavy"), 25)
    assert check.loot == pytest.approx(0.6 * 450)
    assert check.attack and check.gain > check.cost


def test_loot_is_capped_by_free_space():
    check = attack_check(ultima(cargo=500), rival("heavy"), 25)
    assert check.loot == 100


def test_a_loaded_wounded_ultima_does_not_risk_its_cargo():
    # 40 HP, 500 cash on board, against a fresh light rival: losing costs the 500.
    check = attack_check(ultima(hp=40, cargo=500), rival("light"), 25)
    assert not check.attack


def test_a_collector_asks_for_more():
    # A fresh light rival 45 m away: worth it for the hunter, not good enough for a collector.
    hunter = attack_check(ultima(), rival("light"), 45)
    collector = attack_check(ultima(), rival("light"), 45, margin=2.0)
    assert hunter.attack and not collector.attack


def test_driving_far_to_the_fight_costs_time():
    near = attack_check(ultima(), rival("light"), 25)
    far = attack_check(ultima(), rival("light"), 25, ticks_to_fight=100)
    assert far.cost == pytest.approx(near.cost + 100)
    assert near.attack and not far.attack


def test_reason_names_the_numbers():
    text = attack_check(ultima(), rival("heavy"), 25).reason()
    assert "win chance" in text and "expected gain" in text and "expected cost" in text


# The model against real duels played by the engine

def duel_at(gap_m):
    state = create_state_from_file(1)
    street = next(straight_streets(state, 80))
    ours, theirs = on_street(0, street, 10), on_street(1, street, 10 + gap_m)
    state.banks[0].ultimas[0] = ours
    state.banks[1].ultimas[0] = theirs
    return state, ours, theirs


def play_duel(state, ours, theirs):
    """We shoot whenever we can; they shoot back whenever they can once shot at. Nobody moves."""
    fighting_back = False
    while ours.hp > 0 and theirs.hp > 0 and (ours.ammo > 0 or theirs.ammo > 0):
        orders = {}
        if ours.reload_left == 0 and ours.ammo > 0:
            orders[ours.id] = Shoot(theirs.id)
        if fighting_back and theirs.reload_left == 0 and theirs.ammo > 0:
            orders[theirs.id] = Shoot(ours.id)
        play_tick(state, orders)
        fighting_back = fighting_back or ours.id in theirs.shot_by
    if theirs.hp == 0:
        return "win"
    return "lose" if ours.hp == 0 else "draw"


@pytest.mark.parametrize("gap_m", [5, 25, 45, 65])
def test_win_chance_matches_engine_duels(gap_m):
    state, ours, theirs = duel_at(gap_m)
    games = 400
    wins = 0
    for seed in range(games):
        restart(state, ours, theirs, seed)
        wins += play_duel(state, ours, theirs) == "win"
    needed = hits_needed(rules.MAX_HP, rules.FIREPOWER, rules.ARMOR)      # 7 at 15 damage
    one_hit = rules.FIREPOWER - rules.ARMOR
    predicted = duel_odds(needed, needed, hit_chance(gap_m), hit_chance(gap_m),
                          rules.MAX_AMMO, rules.MAX_AMMO, one_hit).win
    # 400 duels: standard error about 0.025, so 0.08 is more than 3 of them.
    assert wins / games == pytest.approx(predicted, abs=0.08)


def test_a_drive_past_with_two_shots_cannot_kill_a_healthy_rival():
    healthy = attack_check(ultima(), rival("heavy"), 25, shots_each=2)
    assert healthy.duel.win == 0 and not healthy.attack
    two_hits = 2 * (rules.FIREPOWER - rules.ARMOR)            # 30 HP: two hits kill
    wounded = attack_check(ultima(), rival("heavy", hp=two_hits), 25, shots_each=2)
    assert wounded.duel.win == pytest.approx(hit_chance(25) ** 2)   # both shots must hit
