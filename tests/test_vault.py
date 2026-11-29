"""Step 5.4 check: repair and ammo refill at the own vault."""

import pytest

from engine import rules
from engine.actions import Move
from engine.game import play_tick
from engine.state import create_state_from_file


@pytest.fixture
def state():
    return create_state_from_file(1)


def test_parked_ultima_repairs_4_hp_per_tick_up_to_full(state):
    ultima = state.banks[0].ultimas[0]          # every Ultima starts parked at its vault
    ultima.hp = 90
    hp_seen = []
    for _ in range(4):
        play_tick(state, {})
        hp_seen.append(ultima.hp)
    assert hp_seen == [94, 98, 100, 100]


def test_ammo_is_refilled_and_paid_from_the_vault(state):
    bank = state.banks[0]
    ultima = bank.ultimas[0]
    ultima.ammo = 2
    cash_before = bank.vault.cash
    play_tick(state, {})
    assert ultima.ammo == rules.MAX_AMMO
    assert bank.vault.cash == cash_before - 10 * rules.AMMO_PRICE
    bought = [e for e in state.events if e["type"] == "ammo_bought"]
    assert bought == [{"day": 1, "tick": 0, "type": "ammo_bought", "ultima": ultima.id, "shots": 10, "cost": 10}]
    play_tick(state, {})                        # already full: nothing more to pay
    assert bank.vault.cash == cash_before - 10


def test_a_poor_vault_buys_what_it_can(state):
    bank = state.banks[0]
    ultima = bank.ultimas[0]
    ultima.ammo = 0
    bank.vault.cash = 3.5
    play_tick(state, {})
    assert ultima.ammo == 3
    assert bank.vault.cash == pytest.approx(0.5)


def test_no_service_away_from_the_vault(state):
    graph = state.graph
    bank = state.banks[0]
    ultima = bank.ultimas[0]
    neighbor = next(iter(graph[bank.vault.node]))
    ultima.hp, ultima.ammo = 50, 5
    play_tick(state, {ultima.id: Move((neighbor,))})   # drives away this tick
    assert (ultima.node, ultima.edge) != (bank.vault.node, None)
    assert (ultima.hp, ultima.ammo) == (50, 5)


def test_no_service_while_dead(state):
    ultima = state.banks[0].ultimas[0]
    ultima.hp, ultima.ammo, ultima.respawn_left = 0, 0, 10
    play_tick(state, {})
    assert (ultima.hp, ultima.ammo) == (0, 0)
