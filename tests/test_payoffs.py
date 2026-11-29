"""Strategist part 2 check: the short fights and the attack or avoid payoff table."""

from types import SimpleNamespace

import pytest

from brains.expected_value import duel_odds, hits_needed
from brains.payoffs import PayoffTable, ShortFight, corrected_for_strength, payoff_table, short_fight
from brains.strategist import CHASE_TICKS
from engine import rules
from engine.actions import Shoot
from engine.game import play_tick
from engine.shooting import hit_chance
from tests.test_expected_value import duel_at
from tests.test_shooting import restart


ONE_HIT = rules.FIREPOWER - rules.ARMOR                              # 15 damage
FULL_HP_HITS = hits_needed(rules.MAX_HP, rules.FIREPOWER, rules.ARMOR)  # seven hits
HIT_AT_25_M = hit_chance(25)


def fight(our_first=0, their_first=1, ticks=CHASE_TICKS, our_needed=FULL_HP_HITS, their_needed=FULL_HP_HITS,
          hit=HIT_AT_25_M, our_ammo=12):
    result, _ = short_fight(our_needed, their_needed, hit, our_first, their_first, ticks,
                            our_ammo, rules.MAX_AMMO, their_damage=ONE_HIT)
    return result


def test_one_shot_each_by_hand():
    # Both shoot on tick 0 and need one hit: both hit 0.25, only we 0.25, only they 0.25.
    result = fight(our_first=0, their_first=0, ticks=1, our_needed=1, their_needed=1, hit=0.5)
    assert (result.win, result.lose, result.both_die) == pytest.approx((0.25, 0.25, 0.25))
    assert result.our_shots == pytest.approx(1)


def test_a_long_fight_with_us_first_is_the_hunters_duel():
    # With time for every shot, "we shoot first, it shoots back a tick later" is duel_odds.
    for hit in (0.9, 0.65, 0.45):
        for our_needed, their_needed in ((7, 7), (4, 4), (2, 4), (4, 2)):
            long_fight = fight(ticks=60, our_needed=our_needed, their_needed=their_needed, hit=hit)
            duel = duel_odds(our_needed, their_needed, hit, hit, 12, 12, their_damage=ONE_HIT)
            assert long_fight.both_die == 0
            assert (long_fight.win, long_fight.lose) == pytest.approx((duel.win, duel.lose))
            assert long_fight.our_shots == pytest.approx(duel.our_shots)
            assert long_fight.damage_taken == pytest.approx(duel.damage_taken)


def test_shooting_first_helps_and_the_chase_length_matters():
    first, together, second = fight(0, 1), fight(0, 0), fight(1, 0)
    assert first.win > together.win
    assert together.win == pytest.approx(second.win)    # see test_shooting_in_the_same_tick_gives_no_first_shot_edge
    assert together.win == pytest.approx(together.lose)            # a fair start is even
    assert first.win == pytest.approx(second.lose)                  # the same fight seen from the other side
    assert fight(ticks=16).win < fight(ticks=CHASE_TICKS).win       # fewer shots: more fights undecided


def engine_short_fights(gap_m, our_first, their_first, ticks=CHASE_TICKS, games=600):
    """Both stand still and shoot whenever they can from their first tick, for `ticks` ticks."""
    state, ours, theirs = duel_at(gap_m)
    won = died = both = 0
    for seed in range(games):
        restart(state, ours, theirs, seed)
        for tick in range(ticks):
            if ours.hp == 0 or theirs.hp == 0:
                break
            orders = {}
            if tick >= our_first and ours.reload_left == 0 and ours.ammo > 0:
                orders[ours.id] = Shoot(theirs.id)
            if tick >= their_first and theirs.reload_left == 0 and theirs.ammo > 0:
                orders[theirs.id] = Shoot(ours.id)
            play_tick(state, orders)
        both += ours.hp == 0 and theirs.hp == 0
        won += ours.hp > 0 and theirs.hp == 0
        died += ours.hp == 0 and theirs.hp > 0
    return won / games, died / games, both / games


@pytest.mark.parametrize("gap_m", [5, 25, 45, 65])
@pytest.mark.parametrize("our_first, their_first", [(0, 1), (0, 0), (1, 0)])
def test_short_fights_match_the_engine(gap_m, our_first, their_first):
    model = fight(our_first, their_first, hit=hit_chance(gap_m))
    engine_won, engine_died, engine_both = engine_short_fights(gap_m, our_first, their_first)
    # 600 fights: standard error about 0.02, so 0.07 is more than 3 of them.
    assert engine_won == pytest.approx(model.win, abs=0.07)
    assert engine_died == pytest.approx(model.lose, abs=0.07)
    assert engine_both == pytest.approx(model.both_die, abs=0.07)


def test_strength_moves_the_odds_and_keeps_the_rest():
    even = ShortFight(win=0.4, lose=0.2, both_die=0.1, our_shots=3, damage_taken=20)
    unchanged = corrected_for_strength(even, 0.5)
    assert (unchanged.win, unchanged.lose) == pytest.approx((0.4, 0.2))
    strong_rival = corrected_for_strength(even, 0.75)               # odds x 1/3: 2 to 1 becomes 2 to 3
    assert (strong_rival.win, strong_rival.lose) == pytest.approx((0.24, 0.36))
    assert strong_rival.both_die == 0.1


def table(aggression, loot, own_loss=40.0, hp=100):
    ours = SimpleNamespace(hp=hp, ammo=12, firepower=rules.FIREPOWER, armor=rules.ARMOR)
    rival = SimpleNamespace(hp=100)
    result, nodes = payoff_table(ours, rival, 25, CHASE_TICKS, aggression, 0.5, loot, own_loss)
    assert nodes > 0
    return result


def test_rows_and_columns_by_hand():
    by_hand = PayoffTable(attack_if_they_attack=-10, attack_if_they_do_not=30, avoid_if_they_attack=-20,
                          aggression=0.25, strength=0.5)
    assert by_hand.attack_value == pytest.approx(0.25 * -10 + 0.75 * 30)
    assert by_hand.avoid_value == pytest.approx(0.25 * -20)
    assert by_hand.attack


def test_a_heavy_rival_of_a_peaceful_bank_is_worth_attacking():
    assert table(aggression=0.05, loot=270).attack


def test_nothing_to_take_from_a_peaceful_bank_means_avoid():
    assert not table(aggression=0.05, loot=0).attack


def test_shooting_in_the_same_tick_gives_no_first_shot_edge():
    # We win only if our last needed hit comes before theirs, in a tick of
    # our own or together with theirs we both die. So starting together is
    # the same for our win and death chances as letting them shoot first.
    for gap_m in (5, 25, 45, 65):
        together, second = fight(0, 0, hit=hit_chance(gap_m)), fight(1, 0, hit=hit_chance(gap_m))
        assert together.win == pytest.approx(second.win)
        assert together.lose + together.both_die == pytest.approx(second.lose)


def test_a_bank_that_always_attacks_makes_attacking_no_better():
    # It shoots in the same tick anyway, so only the loot column could pay, and it never happens.
    always = table(aggression=1.0, loot=270)
    assert always.attack_value == pytest.approx(always.avoid_value, abs=1)
    assert table(aggression=0.5, loot=270).attack


def test_a_wounded_ultima_leaves_a_light_rival_alone():
    assert table(aggression=0.05, loot=90).attack
    assert not table(aggression=0.05, loot=90, hp=40).attack
