"""Step 5.3 check: death, loot and respawn."""

import random

import pytest

from engine import rules
from engine.actions import Move, Shoot
from engine.death import killer_of
from engine.game import play_tick
from engine.line_of_fire import targets_in_line_of_fire
from engine.runner import check_orders
from engine.view import bank_view, ultima_positions
from tests.test_line_of_fire import on_street
from tests.test_shooting import AlwaysHit, duel  # noqa: F401  (duel: the shared fixture)


ONE_HIT_HP = rules.FIREPOWER - rules.ARMOR      # one default hit kills an Ultima with this much HP


def sure_shots(state, *ultimas):
    for ultima in ultimas:
        state.shot_dice[ultima.id] = AlwaysHit()


def last_event(state, event_type):
    return [event for event in state.events if event["type"] == event_type][-1]


def test_killer_takes_60_percent_and_the_rest_is_lost(duel):
    state, a, b = duel
    sure_shots(state, a)
    b.hp, b.cargo = ONE_HIT_HP, 500
    play_tick(state, {a.id: Shoot(b.id)})
    assert b.is_dead and b.cargo == 0
    assert a.cargo == pytest.approx(300)
    death = last_event(state, "death")
    assert (death["victim"], death["killer"]) == (b.id, a.id)
    assert death["loot"] == pytest.approx(300) and death["lost"] == pytest.approx(200)


def test_loot_is_capped_by_free_space(duel):
    state, a, b = duel
    sure_shots(state, a)
    a.cargo = 500
    b.hp, b.cargo = ONE_HIT_HP, 500
    play_tick(state, {a.id: Shoot(b.id)})
    assert a.cargo == pytest.approx(rules.CARGO_CAPACITY)
    assert last_event(state, "death")["lost"] == pytest.approx(400)


def test_killing_each_other_nobody_loots(duel):
    state, a, b = duel
    sure_shots(state, a, b)
    a.hp, a.cargo = ONE_HIT_HP, 200
    b.hp, b.cargo = ONE_HIT_HP, 400
    play_tick(state, {a.id: Shoot(b.id), b.id: Shoot(a.id)})
    assert a.is_dead and b.is_dead
    assert a.cargo == 0 and b.cargo == 0
    deaths = [event for event in state.events if event["type"] == "death"]
    assert sorted(event["lost"] for event in deaths) == [200, 400]
    assert all(event["loot"] == 0 for event in deaths)


def test_top_damage_dealer_is_the_killer():
    dice = random.Random(0)
    assert killer_of({"B0-U0": 20, "B2-U1": 40}, dice) == "B2-U1"
    assert killer_of({"B3-U0": 0, "B2-U1": 20}, dice) == "B2-U1"       # a miss deals nothing


def test_a_tie_is_a_fair_coin_flip():
    dice = random.Random(0)
    picks = [killer_of({"B0-U0": 20, "B2-U1": 20}, dice) for _ in range(4000)]
    assert picks.count("B0-U0") / len(picks) == pytest.approx(0.5, abs=0.03)
    # Same seed, same picks, whatever order the shooters come in.
    first = killer_of({"B2-U1": 20, "B0-U0": 20}, random.Random(0))
    assert first == killer_of({"B0-U0": 20, "B2-U1": 20}, random.Random(0))


def test_two_shooters_tie_one_of_them_loots(duel):
    state, a, b = duel
    c = on_street(2, b.edge, b.progress_m + 10)          # a third bank, 10 m behind b
    state.banks[2].ultimas[0] = c
    sure_shots(state, a, c)
    b.hp, b.cargo = 2 * ONE_HIT_HP, 100
    play_tick(state, {a.id: Shoot(b.id), c.id: Shoot(b.id)})
    assert b.is_dead
    assert sorted([a.cargo, c.cargo]) == [0, pytest.approx(60)]
    assert last_event(state, "death")["killer"] in (a.id, c.id)


def test_respawn_at_vault_after_40_ticks(duel):
    state, a, b = duel
    sure_shots(state, a)
    vault = state.banks[b.bank].vault.node
    state.tick = 10
    b.hp, b.ammo = ONE_HIT_HP, 3
    play_tick(state, {a.id: Shoot(b.id)})               # b dies on tick 10
    while state.tick < 50:
        assert b.is_dead
        play_tick(state, {})
    # Tick 50: back at the vault, ready to act.
    assert not b.is_dead
    assert (b.node, b.edge) == (vault, None)
    assert (b.hp, b.ammo, b.cargo) == (rules.MAX_HP, rules.MAX_AMMO, 0)
    assert last_event(state, "respawn")["tick"] == 49


def test_dead_cannot_be_shot_seen_or_ordered(duel):
    state, a, b = duel
    sure_shots(state, a)
    b.hp = ONE_HIT_HP
    play_tick(state, {a.id: Shoot(b.id)})
    targets = targets_in_line_of_fire(state, ultima_positions(state))
    assert b.id not in targets[a.id] and targets[b.id] == ()
    positions = ultima_positions(state)
    a_view = bank_view(state, state.banks[a.bank], positions, targets)
    assert b.id not in {enemy.id for enemy in a_view.enemies}
    b_view = bank_view(state, state.banks[b.bank], positions, targets)
    assert a.id not in {enemy.id for enemy in b_view.enemies}   # b's teammates are at the vault
    assert [u.respawn_left for u in b_view.ultimas if u.id == b.id] == [rules.RESPAWN_TICKS - 1]
    a.reload_left = 0
    with pytest.raises(ValueError, match="no line of fire"):
        play_tick(state, {a.id: Shoot(b.id)})
    with pytest.raises(ValueError, match="dead"):
        check_orders(state.banks[b.bank], {b.id: Move((b.node,))})


def test_day_end_brings_the_dead_home(duel):
    state, a, b = duel
    sure_shots(state, a)
    state.tick = rules.TICKS_PER_DAY - 5
    b.hp = ONE_HIT_HP
    play_tick(state, {a.id: Shoot(b.id)})
    while state.day == 1:
        play_tick(state, {})
    assert not b.is_dead and b.node == state.banks[b.bank].vault.node


def test_an_ultima_killed_this_tick_does_not_move(duel):
    state, a, b = duel
    sure_shots(state, a)
    b.hp = ONE_HIT_HP
    spot = (b.node, b.edge, b.progress_m)
    play_tick(state, {a.id: Shoot(b.id), b.id: Move((b.edge[1],))})   # b tried to drive away
    assert b.is_dead
    assert (b.node, b.edge, b.progress_m) == spot
