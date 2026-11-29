"""Step 5.5 check: the default fight rule in the shared base."""

from dataclasses import replace

import pytest

from brains.attacker import Attacker
from brains.driving import Driver
from brains.fighting import FLEE_HP, FightRule, add_shots, living_only
from brains.greedy import Greedy
from brains.planner import Planner
from engine.actions import Collect, Move, Shoot
from engine.runner import play_game
from engine.state import create_state_from_file
from engine.view import bank_view, ultima_positions
from engine.line_of_fire import targets_in_line_of_fire
from engine.vision import learn
from tests.test_shooting import duel  # noqa: F401  (the shared duel fixture)


def view_of(state, bank_number):
    positions = ultima_positions(state)
    targets = targets_in_line_of_fire(state, positions)
    return bank_view(state, state.banks[bank_number], positions, targets)


def own(view, ultima_id):
    return next(u for u in view.ultimas if u.id == ultima_id)


def with_ultima(view, ultima_id, **changes):
    """The view with one own Ultima changed, for example as if it had just been shot at."""
    ultimas = tuple(replace(u, **changes) if u.id == ultima_id else u for u in view.ultimas)
    return replace(view, ultimas=ultimas)


def test_shoots_back_at_the_shooter(duel):
    state, a, b = duel
    rule = FightRule(Driver())
    view = with_ultima(view_of(state, 1), b.id, shot_by=(a.id,))
    assert rule.orders(view) == {}                  # the plan keeps the Ultima
    assert rule.shots == {b.id: a.id}


def test_keeps_driving_its_plan_while_shooting_back(duel):
    state, a, b = duel
    plan = {b.id: Move((b.edge[1],))}
    assert add_shots(plan, {b.id: a.id})[b.id] == Shoot(a.id, (b.edge[1],))
    assert add_shots({}, {b.id: a.id})[b.id] == Shoot(a.id)          # waiting: shoots from the spot
    assert add_shots({b.id: Collect()}, {b.id: a.id})[b.id] == Collect()   # a collect keeps its tick


def test_shoots_again_after_reloading(duel):
    state, a, b = duel
    rule = FightRule(Driver())
    rule.orders(with_ultima(view_of(state, 1), b.id, shot_by=(a.id,)))
    rule.orders(with_ultima(view_of(state, 1), b.id, reload_left=1))
    assert rule.shots == {}                         # reloading: just follows the plan
    rule.orders(view_of(state, 1))
    assert rule.shots == {b.id: a.id}


def test_fight_ends_when_the_enemy_leaves_line_of_fire(duel):
    state, a, b = duel
    rule = FightRule(Driver())
    rule.orders(with_ultima(view_of(state, 1), b.id, shot_by=(a.id,)))
    rule.orders(with_ultima(view_of(state, 1), b.id, targets=()))
    assert rule.shots == {} and b.id not in rule.enemy


def knows_whole_map(state, bank_number):
    learn(state, state.banks[bank_number].knowledge, list(state.graph.nodes))


def test_flees_home_at_low_hp(duel):
    state, a, b = duel
    knows_whole_map(state, 1)
    rule = FightRule(Driver())
    view = with_ultima(view_of(state, 1), b.id, shot_by=(a.id,), hp=FLEE_HP)
    order = rule.orders(view)[b.id]
    assert isinstance(order, Shoot) and order.target == a.id      # shoots back on the way
    assert order.path[-1] == view.vault_node
    assert rule.leaving_work == {b.id}


def test_flees_home_without_ammo(duel):
    state, a, b = duel
    knows_whole_map(state, 1)
    view = with_ultima(view_of(state, 1), b.id, shot_by=(a.id,), ammo=0)
    assert isinstance(FightRule(Driver()).orders(view)[b.id], Move)


def test_waits_at_the_vault_until_fully_repaired():
    state = create_state_from_file(1)
    view = view_of(state, 0)
    parked = view.ultimas[0]
    orders = FightRule(Driver()).orders(with_ultima(view, parked.id, hp=60))
    assert parked.id in orders and orders[parked.id] is None


def test_planner_never_starts_a_fight_but_the_attacker_does(duel):
    state, a, b = duel
    assert own(view_of(state, 0), a.id).targets == (b.id,)
    planner_rule = FightRule(Driver())
    assert planner_rule.orders(view_of(state, 0)) == {} and planner_rule.shots == {}
    knows_whole_map(state, 0)
    attack = FightRule(Driver(), attack_on_sight=True).orders(view_of(state, 0))[a.id]
    assert isinstance(attack, Shoot) and attack.target == b.id


def test_the_attacker_chases_a_target_in_sight(duel):
    state, a, b = duel
    knows_whole_map(state, 0)
    rule = FightRule(Driver(), attack_on_sight=True)
    rule.orders(view_of(state, 0))                  # the fight starts
    out_of_line = with_ultima(view_of(state, 0), a.id, targets=(), reload_left=1)
    chase = rule.orders(out_of_line)[a.id]
    assert isinstance(chase, Move) and chase.path[-1] == b.edge[1]   # where b is heading
    assert rule.leaving_work == {a.id}


def test_dead_ultimas_get_no_orders(duel):
    state, a, b = duel
    b.hp, b.respawn_left = 0, 10
    view = view_of(state, 1)
    assert b.id not in {u.id for u in living_only(view).ultimas}
    assert b.id not in Planner().decide(view)
    assert b.id not in Greedy().decide(view)


@pytest.mark.parametrize("layout", [1, 21])
def test_a_week_with_an_attacker_runs_and_planners_lose_no_cash_at_day_end(layout):
    state = create_state_from_file(layout)
    play_game(state, [Attacker()] + [Planner() for _ in range(4)])
    types = [event["type"] for event in state.events]
    assert "shot" in types and "death" in types
    assert not any(e["type"] == "day_end_loss" and not e["ultima"].startswith("B0") for e in state.events)
