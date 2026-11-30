"""Step 5.2 check: shooting, hit chance, damage, ammo and reload, and scripted duels."""

import math

import pytest

from engine import rules
from engine.actions import Shoot
from engine.game import play_tick
from engine.shooting import damage, hit_chance
from engine.state import create_state_from_file
from tests.test_line_of_fire import on_street, straight_streets

GAP_M = 25                      # duel distance on the straight street
EXPECTED_HIT = 0.9 - 0.5 * GAP_M / rules.SHOT_RANGE_M   # hit chance at 25 m (0.73 with the 75 m range)


class AlwaysHit:
    """Dice that always hit, so a test knows exactly what happens."""

    def random(self):
        return 0.0


@pytest.fixture
def duel():
    """A fresh state with B0-U0 and B1-U0 facing each other 25 m apart on a straight street.

    Every other Ultima stays parked at its vault.
    """
    state = create_state_from_file(1)
    street = next(straight_streets(state, 80))
    a = on_street(0, street, 10)
    b = on_street(1, street, 10 + GAP_M)
    state.banks[0].ultimas[0] = a
    state.banks[1].ultimas[0] = b
    return state, a, b


def restart(state, a, b, seed):
    """Back to full health on Monday morning, with fresh dice."""
    state.day, state.tick = 1, 0
    state.shot_seed = seed
    state.shot_dice.clear()
    for ultima in (a, b):
        ultima.hp, ultima.ammo, ultima.reload_left, ultima.shot_by = rules.MAX_HP, rules.MAX_AMMO, 0, ()
        ultima.respawn_left, ultima.cargo = 0, 0.0


def test_hit_chance_and_damage_numbers():
    assert hit_chance(0) == pytest.approx(0.9)
    assert hit_chance(rules.SHOT_RANGE_M / 2) == pytest.approx(0.65)
    assert hit_chance(rules.SHOT_RANGE_M) == pytest.approx(0.4)
    assert damage(rules.FIREPOWER, rules.ARMOR) == 15     # seven hits kill
    assert damage(8, 5) == rules.MIN_DAMAGE


def test_a_shot_uses_ammo_and_must_reload(duel):
    state, a, b = duel
    play_tick(state, {a.id: Shoot(b.id)})            # tick 0
    assert a.ammo == rules.MAX_AMMO - 1
    assert b.shot_by == (a.id,)
    assert a.reload_left == 1                        # tick 1: still reloading
    with pytest.raises(ValueError, match="reloading"):
        play_tick(state, {a.id: Shoot(b.id)})


def test_can_shoot_again_two_ticks_later(duel):
    state, a, b = duel
    play_tick(state, {a.id: Shoot(b.id)})            # tick 0
    play_tick(state, {})                             # tick 1: free to do something else
    assert b.shot_by == ()                           # nobody shot at it on tick 1
    play_tick(state, {a.id: Shoot(b.id)})            # tick 2
    assert a.ammo == rules.MAX_AMMO - 2


def test_shoot_and_drive_in_the_same_tick(duel):
    state, a, b = duel
    state.shot_dice[a.id] = AlwaysHit()
    play_tick(state, {a.id: Shoot(b.id, path=(a.edge[1],))})
    assert b.hp == rules.MAX_HP - damage(rules.FIREPOWER, rules.ARMOR)
    assert a.progress_m == pytest.approx(10 + rules.SPEED_M_PER_TICK)   # and it drove on
    shot = [e for e in state.events if e["type"] == "shot"][-1]
    assert shot["meters"] == pytest.approx(GAP_M, abs=0.5)    # fired from where it stood


def test_no_ammo_no_shot(duel):
    state, a, b = duel
    a.ammo = 0
    with pytest.raises(ValueError, match="no ammo"):
        play_tick(state, {a.id: Shoot(b.id)})


def test_no_line_of_fire_no_shot(duel):
    state, a, b = duel
    parked_enemy = state.banks[2].ultimas[0]          # at its vault, far away
    with pytest.raises(ValueError, match="no line of fire"):
        play_tick(state, {a.id: Shoot(parked_enemy.id)})


def test_hit_rate_matches_the_chance(duel):
    state, a, b = duel
    hits = shots = 0
    for _ in range(3000):
        a.ammo, a.reload_left, b.hp = rules.MAX_AMMO, 0, rules.MAX_HP
        play_tick(state, {a.id: Shoot(b.id)})
        hits += b.hp < rules.MAX_HP
        shots += 1
        state.tick = 0
    # 3000 shots: the standard error is about 0.009, so 0.03 is more than 3 of them.
    assert hits / shots == pytest.approx(EXPECTED_HIT, abs=0.03)


def kill_chance_with_full_ammo(hit: float) -> float:
    """Chance of enough hits to kill (7 at 15 damage) in 12 shots."""
    hits_needed = math.ceil(rules.MAX_HP / damage(rules.FIREPOWER, rules.ARMOR))
    shots = rules.MAX_AMMO
    return sum(math.comb(shots, k) * hit**k * (1 - hit)**(shots - k) for k in range(hits_needed, shots + 1))


def test_one_sided_duel_ends_as_expected_on_average(duel):
    """B never fights back. A shoots whenever it can, until B is down or A is out of ammo."""
    state, a, b = duel
    games = 600
    kills = 0
    for seed in range(games):
        restart(state, a, b, seed)
        while b.hp > 0 and a.ammo > 0:
            play_tick(state, {a.id: Shoot(b.id)} if a.reload_left == 0 else {})
        kills += b.hp == 0
    expected = kill_chance_with_full_ammo(EXPECTED_HIT)   # about 0.94
    assert kills / games == pytest.approx(expected, abs=0.04)


def test_two_sided_duel_is_even(duel):
    """Both shoot whenever they can. Same chances, so each should win about half."""
    state, a, b = duel
    games = 600
    a_wins = b_wins = 0
    for seed in range(games):
        restart(state, a, b, seed)
        while a.hp > 0 and b.hp > 0 and (a.ammo > 0 or b.ammo > 0):
            orders = {}
            if a.reload_left == 0 and a.ammo > 0:
                orders[a.id] = Shoot(b.id)
            if b.reload_left == 0 and b.ammo > 0:
                orders[b.id] = Shoot(a.id)
            play_tick(state, orders)
        a_wins += b.hp == 0 and a.hp > 0
        b_wins += a.hp == 0 and b.hp > 0
    # Most duels end with a winner; some end with both dead in the same tick.
    assert a_wins + b_wins > 0.75 * games
    assert a_wins / (a_wins + b_wins) == pytest.approx(0.5, abs=0.07)


def test_same_seed_same_shots(duel):
    state, a, b = duel
    results = []
    for _ in range(2):
        restart(state, a, b, seed=7)
        for _ in range(10):
            play_tick(state, {a.id: Shoot(b.id)} if a.reload_left == 0 else {})
        results.append(b.hp)
    assert results[0] == results[1]
