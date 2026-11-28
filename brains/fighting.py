"""The default fight rule (shared base, used by every brain).

Each tick, before any planning, the fight rule looks at every living own
Ultima and may take over its order:
* Flee: HP at or below FLEE_HP, or no ammo left. It stops fighting and
  drives home. Its trip is dropped (the brain puts the ATMs back in the pool).
* Repair: standing at the own vault with HP below full. It waits there
  until fully repaired (4 HP per tick), then goes back to work.
* Shoot back: it was shot at, and the shooter is in line of fire. It shoots
  whenever its reload allows and holds its spot in between, so the duel
  goes on. The fight is over once the enemy leaves line of fire or dies.
Every other Ultima follows its brain's plan.

With attack_on_sight (only for the test attacker, brains/attacker.py) an
Ultima also starts fights: it shoots any enemy in line of fire.

The numbers are first guesses, to tune at Gate B.
"""

from dataclasses import replace

from brains.driving import standing_at
from engine import rules
from engine.actions import Shoot

FLEE_HP = 40                 # two more hits at the default damage of 20


def living_only(view):
    """The same view without dead Ultimas: brains give them no orders."""
    return replace(view, ultimas=tuple(u for u in view.ultimas if u.respawn_left == 0))


def without(view, ultima_ids):
    """The same view without these Ultimas, so the plan leaves them alone."""
    return replace(view, ultimas=tuple(u for u in view.ultimas if u.id not in ultima_ids))


class FightRule:
    def __init__(self, driver, flee_hp: int = FLEE_HP, attack_on_sight: bool = False):
        self.driver = driver
        self.flee_hp = flee_hp
        self.attack_on_sight = attack_on_sight
        self.enemy = {}             # own Ultima id -> enemy it is fighting
        self.fleeing = set()        # own Ultimas that started fleeing this tick

    def forget(self, ultima_id) -> None:
        self.enemy.pop(ultima_id, None)

    def orders(self, view) -> dict:
        """Orders that replace the plan this tick (a Shoot, a Move home, or None to hold or wait)."""
        self.fleeing = set()
        orders = {}
        for ultima in view.ultimas:
            if self.must_flee(ultima):
                self.forget(ultima.id)
                if not standing_at(ultima, view.vault_node):
                    self.fleeing.add(ultima.id)
                    orders[ultima.id] = self.driver.move_to(view, ultima, view.vault_node)
                    continue
            if standing_at(ultima, view.vault_node) and ultima.hp < rules.MAX_HP:
                orders[ultima.id] = None            # repairing
                continue
            enemy = self.current_enemy(ultima)
            if enemy is not None:
                orders[ultima.id] = Shoot(enemy) if ultima.reload_left == 0 else None
        return orders

    def must_flee(self, ultima) -> bool:
        return ultima.hp <= self.flee_hp or ultima.ammo == 0

    def current_enemy(self, ultima) -> str | None:
        """The enemy to shoot at, or None when this Ultima is not in a fight."""
        shooters_in_sight = [enemy for enemy in ultima.shot_by if enemy in ultima.targets]
        if shooters_in_sight:
            self.enemy[ultima.id] = shooters_in_sight[0]
        elif self.attack_on_sight and ultima.id not in self.enemy and ultima.targets:
            self.enemy[ultima.id] = ultima.targets[0]
        enemy = self.enemy.get(ultima.id)
        if enemy is not None and enemy not in ultima.targets:
            self.forget(ultima.id)              # it left line of fire, or died
            return None
        return enemy
