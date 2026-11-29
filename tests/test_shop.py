"""Step 5.6 check: buying upgrades at a shop, and what each upgrade changes."""

import pytest

from engine import rules
from engine.actions import Buy, Shoot
from engine.cash import collect
from engine.death import respawn
from engine.game import end_day, play_tick
from engine.movement import speed_m
from engine.shooting import damage
from engine.state import create_state_from_file
from tests.test_death import sure_shots
from tests.test_shooting import duel  # noqa: F401  (the shared duel fixture)


@pytest.fixture
def at_shop():
    """B0-U0 parked at a shop, with plenty of vault cash."""
    state = create_state_from_file(1)
    ultima = state.banks[0].ultimas[0]
    ultima.node = state.shops[0].node
    state.banks[0].vault.cash = 5000
    return state, ultima


def test_buying_tiers_in_order_with_prices(at_shop):
    state, ultima = at_shop
    vault = state.banks[0].vault
    for tier, speed in enumerate((38, 41, 44), start=1):
        play_tick(state, {ultima.id: Buy("speed")})
        assert ultima.upgrades["speed"] == tier and ultima.top_speed == speed
    assert vault.cash == 5000 - sum(rules.UPGRADE_PRICES)
    assert [e["price"] for e in state.events if e["type"] == "buy"] == list(rules.UPGRADE_PRICES)
    with pytest.raises(ValueError, match="top tier"):
        play_tick(state, {ultima.id: Buy("speed")})


def test_the_vault_keeps_its_reserve(at_shop):
    state, ultima = at_shop
    first_price = rules.UPGRADE_PRICES[0]
    state.banks[0].vault.cash = rules.VAULT_RESERVE + first_price - 1
    with pytest.raises(ValueError, match="must keep"):
        play_tick(state, {ultima.id: Buy("armor")})
    state.banks[0].vault.cash = rules.VAULT_RESERVE + first_price
    play_tick(state, {ultima.id: Buy("armor")})
    assert state.banks[0].vault.cash == rules.VAULT_RESERVE


def test_only_at_a_shop_and_only_known_upgrades(at_shop):
    state, ultima = at_shop
    with pytest.raises(ValueError, match="unknown upgrade"):
        play_tick(state, {ultima.id: Buy("vision")})
    other = state.banks[0].ultimas[1]                # parked at its vault
    with pytest.raises(ValueError, match="not standing at a shop"):
        play_tick(state, {other.id: Buy("speed")})


def test_each_upgrade_changes_its_stat():
    state = create_state_from_file(1)
    ultima = state.banks[0].ultimas[0]
    ultima.upgrades = {"speed": 1, "cargo": 2, "armor": 3, "firepower": 1, "ammo": 1}
    assert speed_m(ultima) == 38
    ultima.cargo = 450                                # half of 900: 85 percent of top speed
    assert speed_m(ultima) == pytest.approx(38 * 0.85)
    assert (ultima.cargo_capacity, ultima.armor, ultima.firepower, ultima.max_ammo) == (900, 14, 50, 16)
    assert damage(ultima.firepower, rules.ARMOR) == 45
    assert damage(rules.FIREPOWER, ultima.armor) == 31


def test_bigger_cargo_collects_more():
    state = create_state_from_file(1)
    ultima = state.banks[0].ultimas[0]
    atm = state.banks[0].atms[0]
    ultima.node, atm.cash, ultima.cargo = atm.node, 300, 600
    ultima.upgrades["cargo"] = 1
    assert collect(state, ultima) == 150


def test_damage_uses_shooter_firepower_and_target_armor(duel):
    state, a, b = duel
    sure_shots(state, a)
    a.upgrades["firepower"] = 3                       # 60
    b.upgrades["armor"] = 1                           # 8
    play_tick(state, {a.id: Shoot(b.id)})
    assert b.hp == rules.MAX_HP - 52


def test_bigger_ammo_capacity_is_filled_at_the_vault():
    state = create_state_from_file(1)
    ultima = state.banks[0].ultimas[0]                # parked at its vault
    ultima.upgrades["ammo"] = 2                       # 20 shots
    cash_before = state.banks[0].vault.cash
    play_tick(state, {})
    assert ultima.ammo == 20
    assert state.banks[0].vault.cash == cash_before - 8


def test_upgrades_last_through_death_and_day_end():
    state = create_state_from_file(1)
    ultima = state.banks[0].ultimas[0]
    ultima.upgrades["ammo"] = 1
    respawn(ultima, state.banks[0].vault.node)
    assert ultima.upgrades == {"ammo": 1} and ultima.ammo == 16
    end_day(state)
    assert ultima.upgrades == {"ammo": 1} and ultima.ammo == 16
