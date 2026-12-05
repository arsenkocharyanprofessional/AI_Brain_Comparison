"""Repair and ammo at the own vault (the game rules, Vault).

An Ultima that ends a tick standing at its own vault is serviced
automatically, at no action cost, right after the cash drop off:
* it repairs REPAIR_HP_PER_TICK (4) HP, up to full,
* its ammo is refilled to full, paid from the vault at AMMO_PRICE (1) cash
  per shot; if the vault cannot pay for all of it, it buys what it can.
It can leave at any time. The free full reload at day end is separate.
"""

from engine import rules
from engine.cash import standing_at
from engine.events import log_event
from engine.state import GameState, Ultima, Vault


def repair(ultima: Ultima) -> None:
    ultima.hp = min(rules.MAX_HP, ultima.hp + rules.REPAIR_HP_PER_TICK)


def refill_ammo(ultima: Ultima, vault: Vault) -> int:
    """Buy missing shots from the vault. Returns how many were bought."""
    missing = ultima.max_ammo - ultima.ammo
    affordable = int(vault.cash // rules.AMMO_PRICE)
    bought = min(missing, affordable)
    ultima.ammo += bought
    vault.cash -= bought * rules.AMMO_PRICE
    return bought


def service_at_vault(state: GameState) -> None:
    for bank in state.banks:
        for ultima in bank.ultimas:
            if ultima.is_dead or not standing_at(ultima, bank.vault.node):
                continue
            repair(ultima)
            bought = refill_ammo(ultima, bank.vault)
            if bought > 0:
                log_event(state, "ammo_bought", ultima=ultima.id, shots=bought,
                          cost=bought * rules.AMMO_PRICE)
