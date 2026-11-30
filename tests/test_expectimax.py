"""Tactician part 1 check: the Expectimax fight search."""

import random
import statistics

import pytest

from brains.expectimax import (LEAF_GRID_M, Expectimax, Fighter, fight_over, play_tick, repair_cost,
                               rival_joint_moves, stand_and_shoot, volley_outcomes)
from engine import rules
from engine.actions import Shoot
from engine.game import play_tick as engine_tick
from engine.shooting import hit_chance
from tests.test_expected_value import duel_at
from tests.test_shooting import restart

DEAD_TICKS_COST = rules.RESPAWN_TICKS       # an own Ultima dying costs its cargo plus 40 ticks
ONE_HIT = rules.FIREPOWER - rules.ARMOR      # 15 damage: seven hits kill a fresh Ultima


def own(x=0.0, hp=100, cargo=0.0, speed=35.0, reload_left=0, home_m=None, ammo=12, name="A0"):
    return Fighter(name, True, x, hp, ammo, reload_left, speed, rules.FIREPOWER, rules.ARMOR,
                   at_stake=cargo + DEAD_TICKS_COST, start_hp=hp, home_m=home_m)


def rival(x=30.0, hp=100, loot=0.0, speed=35.0, reload_left=0, last_move="toward", ammo=12, name="B0"):
    return Fighter(name, False, x, hp, ammo, reload_left, speed, rules.FIREPOWER, rules.ARMOR,
                   at_stake=loot, start_hp=hp, last_move=last_move)


def best_moves(fighters, depth=3):
    return Expectimax(node_limit=10**9, max_depth=depth).plan(fighters).moves


# Hand cases where the right move is clear

def test_chases_a_wounded_rival_fleeing_with_loot():
    # Two hits kill it, it carries heavy cash and drives away slower than us.
    fighters = [own(), rival(40, hp=2 * ONE_HIT, loot=270, speed=27, last_move="away")]
    assert best_moves(fighters) == {"A0": "toward"}


def test_does_not_chase_an_empty_rival():
    fighters = [own(), rival(40, hp=2 * ONE_HIT, loot=0, last_move="away")]
    assert best_moves(fighters)["A0"] != "toward"


def test_runs_home_when_wounded_and_heavy_with_the_vault_close():
    fighters = [own(hp=2 * ONE_HIT, cargo=450, home_m=40), rival(30)]     # two hits from death
    plan = Expectimax(node_limit=10**9, max_depth=3).plan(fighters)
    assert plan.moves == {"A0": "away"}
    assert plan.option_values[("away",)] > plan.option_values[("hold",)] + 100


def test_a_teammate_in_range_makes_the_fight_worth_more():
    alone = Expectimax(node_limit=10**9, max_depth=2).plan([own(), rival(30, loot=90)])
    helped = Expectimax(node_limit=10**9, max_depth=2).plan([own(), own(-40, name="A1"), rival(30, loot=90)])
    assert helped.value > alone.value + 30
    assert set(helped.moves) == {"A0", "A1"}


# The rules of one tick

def test_one_sure_kill_by_hand():
    # A rival 1 hit from death that cannot shoot back (reloading), 25 m away.
    fighters = (own(), rival(25, hp=ONE_HIT, loot=100, reload_left=1))
    outcomes = volley_outcomes(fighters)
    assert len(outcomes) == 2
    (hit_odds, after_hit, cash_hit), (miss_odds, after_miss, cash_miss) = outcomes
    assert hit_odds == pytest.approx(hit_chance(25)) and miss_odds == pytest.approx(1 - hit_chance(25))
    assert cash_hit == 100 - rules.AMMO_PRICE and not after_hit[1].alive
    assert cash_miss == -rules.AMMO_PRICE and after_miss[0].ammo == 11


def test_a_killer_that_dies_in_the_same_tick_loots_nothing():
    fighters = (own(hp=ONE_HIT), rival(0, hp=ONE_HIT, loot=100))
    both_hit = volley_outcomes(fighters)[0]           # the first outcome: every shot hits
    chance, after, cash = both_hit
    assert chance == pytest.approx(0.9 * 0.9)
    assert not after[0].alive and not after[1].alive
    assert cash == -(DEAD_TICKS_COST + rules.AMMO_PRICE)


def test_reaching_the_safe_zone_ends_the_fight():
    start = (own(home_m=30), rival(30))
    after = play_tick(start, start, {"A0": "away", "B0": "toward"})
    assert after[0].safe and fight_over(after)


def test_driving_is_from_the_start_of_the_tick():
    start = (own(), rival(30, speed=20))
    after = play_tick(start, start, {"A0": "toward", "B0": "away"})
    assert after[0].x == 30 and after[1].x == 50           # we drive to where it was


def test_the_rival_mostly_follows_the_default_fight_rule():
    chasing = dict((tuple(m.values())[0], c) for c, m in rival_joint_moves([own(), rival(30)]))
    assert chasing["toward"] == pytest.approx(0.8)
    fleeing = dict((tuple(m.values())[0], c) for c, m in rival_joint_moves([own(), rival(30, hp=40)]))
    assert fleeing["away"] == pytest.approx(0.8) and sum(fleeing.values()) == pytest.approx(1)


# The leaf score: standing still and shooting

def test_stand_and_shoot_by_hand():
    # A rival that cannot shoot (no ammo) and dies to one hit: we shoot until we hit
    # or our 12 shots are gone. Hit on shot k: 100 loot minus k shots; all miss: minus 12.
    fighters = (own(), rival(25, hp=ONE_HIT, loot=100, ammo=0))
    p, shots = hit_chance(25), rules.MAX_AMMO
    expected = sum(p * (1 - p) ** (k - 1) * (100 - k) for k in range(1, shots + 1)) - (1 - p) ** shots * shots
    assert stand_and_shoot(fighters) == pytest.approx(expected)


def stand_and_shoot_from_the_tick_rules(fighters) -> float:
    """The leaf score worked out slowly with the search's own tick rules (volley_outcomes)."""
    still = tuple(f._replace(x=round(f.x / LEAF_GRID_M) * LEAF_GRID_M) for f in fighters)

    def value(fighters):
        if fight_over(fighters):
            return -repair_cost(fighters)
        total = all_miss = 0.0
        for chance_1, after_1, cash_1 in volley_outcomes(fighters):
            for chance_2, after_2, cash_2 in volley_outcomes(tick_on(after_1)):
                end = tick_on(after_2)
                if end == fighters:
                    all_miss += chance_1 * chance_2
                    total += chance_1 * chance_2 * (cash_1 + cash_2)
                else:
                    total += chance_1 * chance_2 * (cash_1 + cash_2 + value(end))
        return -repair_cost(fighters) if all_miss > 1 - 1e-12 else total / (1 - all_miss)

    def tick_on(fighters):
        return tuple(f._replace(reload_left=max(0, f.reload_left - 1)) for f in fighters)

    return value(still)


def test_the_fast_leaf_score_follows_the_tick_rules():
    rng = random.Random(1)
    for _ in range(30):
        n_ours, n_theirs = rng.choice([(1, 1), (2, 1), (1, 2), (2, 2)])
        fighters = []
        for k in range(n_ours + n_theirs):
            make = own if k < n_ours else rival
            fighter = make(rng.uniform(-40, 90), hp=rng.choice([15, 40, 70, 100]), ammo=rng.randint(0, 4),
                           reload_left=rng.choice([0, 0, 1]), name=f"F{k}")
            fighters.append(fighter._replace(at_stake=rng.uniform(0, 500), firepower=rng.choice([20, 25]),
                                             safe=rng.random() < 0.05))
        assert stand_and_shoot(fighters) == pytest.approx(stand_and_shoot_from_the_tick_rules(fighters), abs=1e-9)


def chances(gap_m, their_reload):
    """Win and death chances from stand_and_shoot, read off by changing what is at stake."""
    def score(loot, stake):
        return stand_and_shoot((own()._replace(at_stake=stake), rival(gap_m, loot=loot, reload_left=their_reload)))
    base = score(0, 0)
    return (score(1000, 0) - base) / 1000, (base - score(0, 1000)) / 1000


def engine_duels(gap_m, together, games=600):
    """Both stand still; they shoot from the first tick (together) or once shot at."""
    state, ours, theirs = duel_at(gap_m)
    won = died = 0
    for seed in range(games):
        restart(state, ours, theirs, seed)
        fighting_back = together
        while ours.hp > 0 and theirs.hp > 0 and (ours.ammo > 0 or theirs.ammo > 0):
            orders = {}
            if ours.reload_left == 0 and ours.ammo > 0:
                orders[ours.id] = Shoot(theirs.id)
            if fighting_back and theirs.reload_left == 0 and theirs.ammo > 0:
                orders[theirs.id] = Shoot(ours.id)
            engine_tick(state, orders)
            fighting_back = fighting_back or ours.id in theirs.shot_by
        died += ours.hp == 0
        won += ours.hp > 0 and theirs.hp == 0
    return won / games, died / games


@pytest.mark.parametrize("gap_m", [5, 25, 45, 65])      # at 65 m about half the duels run out of ammo
@pytest.mark.parametrize("together", [True, False])
def test_stand_and_shoot_matches_engine_duels(gap_m, together):
    model_win, model_death = chances(gap_m, their_reload=0 if together else 1)
    engine_win, engine_death = engine_duels(gap_m, together)
    # 600 duels: standard error about 0.02, so 0.07 is more than 3 of them.
    assert engine_win == pytest.approx(model_win, abs=0.07)
    assert engine_death == pytest.approx(model_death, abs=0.07)


# The search itself

def play_out(fighters, depth, rng) -> float:
    """One random fight in the same picture, our side following the search every tick."""
    cash = 0.0
    while depth > 0 and not fight_over(fighters):
        our_moves = Expectimax(node_limit=10**9, max_depth=depth).plan(fighters).moves
        outcomes = volley_outcomes(fighters)
        chance, after_shots, gained = rng.choices(outcomes, weights=[o[0] for o in outcomes])[0]
        moves = rival_joint_moves(fighters)
        _, their_moves = rng.choices(moves, weights=[m[0] for m in moves])[0]
        cash += gained
        fighters = play_tick(fighters, after_shots, {**our_moves, **their_moves})
        depth -= 1
    if fight_over(fighters):
        return cash - repair_cost(fighters)
    return cash + stand_and_shoot(fighters)


def test_the_expected_value_matches_random_play_outs():
    fighters = (own(), rival(40, hp=70, loot=270, speed=27, last_move="away"))
    plan = Expectimax(node_limit=10**9, max_depth=2).plan(fighters)
    rng = random.Random(7)
    results = [play_out(fighters, 2, rng) for _ in range(800)]
    error = statistics.stdev(results) / len(results) ** 0.5
    assert statistics.mean(results) == pytest.approx(plan.value, abs=4 * error)


def test_the_node_limit_stops_deepening():
    fighters = [own(), rival(30, loot=90)]
    unlimited = Expectimax(node_limit=10**9, max_depth=3).plan(fighters)
    assert unlimited.depth == 3
    small = Expectimax(node_limit=100, max_depth=3).plan(fighters)
    assert small.depth == 1 and small.nodes > 0          # one tick ahead is always searched
    default = Expectimax().plan(fighters)
    assert default.depth == 3 and default.moves == unlimited.moves



def two_against_one():
    return [own(), own(-10, name="A1"), rival(30, loot=90)]


def two_against_two():
    return [*two_against_one(), rival(40, loot=90, name="B1")]


def test_hard_stop_cuts_the_search_but_keeps_the_finished_answer():
    # 2 against 1 on a fresh cache: about 30000 leaf states for one tick ahead, 220000 for two
    search = Expectimax(max_depth=2, leaf_state_limit=100_000)
    plan = search.plan(two_against_one())
    assert plan.depth == 1
    assert search.hard_stops == 1


def test_hard_stop_before_one_tick_ahead_gives_no_plan():
    search = Expectimax(leaf_state_limit=10)
    assert search.plan(two_against_two()) is None
    assert search.hard_stops == 1


def test_hard_stop_changes_nothing_when_not_reached():
    unlimited = Expectimax(max_depth=1, leaf_state_limit=10**9).plan(two_against_one())
    default = Expectimax(max_depth=1).plan(two_against_one())
    assert default.moves == unlimited.moves and default.value == pytest.approx(unlimited.value)


def test_leaf_states_are_counted_the_same_by_every_search_object():
    first, second = Expectimax(max_depth=1), Expectimax(max_depth=1)
    first.plan(two_against_one())
    second.plan(two_against_one())
    assert first.leaf_states == second.leaf_states > 0
