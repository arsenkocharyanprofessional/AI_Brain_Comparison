"""Shops: upgrades bought per Ultima (the game rules, Shops).

* An Ultima standing at a shop spends its action to buy the next tier of
  one upgrade (speed, cargo, armor, firepower, ammo capacity).
* The price is paid from its bank's vault, which must keep at least
  VAULT_RESERVE (300) after paying.
* Tiers are bought in order, up to tier 3. An upgrade belongs to that
  Ultima and lasts all week, through deaths and day ends.
* A bigger ammo capacity is filled at the vault (1 cash per shot), like
  any other missing ammo.
"""

from engine import rules
from engine.events import log_event
from engine.state import GameState, Ultima

MAX_TIER = len(rules.UPGRADE_PRICES)


def next_price(ultima, upgrade: str) -> int | None:
    """Price of the next tier of this upgrade, or None when it is already at the top tier.

    Works on an Ultima or on a brain's view of one (anything with .upgrades).
    """
    tier = ultima.upgrades.get(upgrade, 0)
    if tier >= MAX_TIER:
        return None
    return rules.UPGRADE_PRICES[tier]


def can_afford(vault_cash: float, price: int) -> bool:
    return vault_cash - price >= rules.VAULT_RESERVE


def buy(state: GameState, ultima: Ultima, upgrade: str) -> None:
    """A purchase that breaks the rules is a bug in a brain, so it stops the game."""
    if upgrade not in rules.UPGRADE_LEVELS:
        raise ValueError(f"{ultima.id} asked for an unknown upgrade: {upgrade}")
    shop_nodes = {shop.node for shop in state.shops}
    if ultima.edge is not None or ultima.node not in shop_nodes:
        raise ValueError(f"{ultima.id} is not standing at a shop")
    price = next_price(ultima, upgrade)
    if price is None:
        raise ValueError(f"{ultima.id} already has the top tier of {upgrade}")
    vault = state.banks[ultima.bank].vault
    if not can_afford(vault.cash, price):
        raise ValueError(f"{ultima.id} cannot buy {upgrade}: the vault must keep {rules.VAULT_RESERVE}")
    vault.cash -= price
    ultima.upgrades[upgrade] = ultima.upgrades.get(upgrade, 0) + 1
    log_event(state, "buy", ultima=ultima.id, upgrade=upgrade,
              tier=ultima.upgrades[upgrade], price=price)
