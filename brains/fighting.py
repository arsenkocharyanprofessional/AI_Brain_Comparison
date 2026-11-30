"""The default fight rule (shared base, used by every brain).

Each tick, before any planning, the fight rule looks at every living own
Ultima. It may take over its order, or add a shot to it:
* Flee: HP at or below FLEE_HP, or no ammo left. It stops working and
  drives home, shooting back on the way when it can. Its trip is dropped
  (the brain puts the ATMs back in the pool).
* Repair: standing at the own vault with HP below full. It waits there
  until fully repaired (4 HP per tick), then goes back to work.
* Shoot back: it was shot at, and the shooter is in line of fire. It
  shoots whenever its reload allows and keeps following its plan, since an
  Ultima may drive and shoot in the same tick. The fight is over once the
  enemy leaves line of fire or dies.
Every other Ultima simply follows its brain's plan.

With attack_on_sight (only for the test attacker, brains/attacker.py) an
Ultima also starts fights: it shoots any enemy in line of fire and chases
it while it is in sight, for up to CHASE_TICKS.

The numbers are first guesses, to tune at Gate B.
"""

from dataclasses import replace

from brains.driving import standing_at
from brains.exploration import heading_to
from engine import rules
from engine.actions import Move, Shoot

FLEE_HP = 40                 # three more hits at the default damage of 15 (two at 30, Gate B)
CHASE_TICKS = 30             # test attacker only: how long it follows a target in sight


def living_only(view):
    """The same view without dead Ultimas: brains give them no orders."""
    return replace(view, ultimas=tuple(u for u in view.ultimas if u.respawn_left == 0))


def without(view, ultima_ids):
    """The same view without these Ultimas, so the plan leaves them alone."""
    return replace(view, ultimas=tuple(u for u in view.ultimas if u.id not in ultima_ids))


def can_shoot(ultima) -> bool:
    return ultima.ammo > 0 and ultima.reload_left == 0


def shoot_while(order, target: str) -> Shoot:
    """Shoot at target and still carry out a Move order (or a wait) in the same tick."""
    path = order.path if isinstance(order, Move) else ()
    return Shoot(target, path)


def add_shots(orders: dict, shots: dict) -> dict:
    """The plan's orders with this tick's shots (own Ultima id -> enemy) added.

    A collect (or a purchase) keeps its tick: the brain already counted on
    it, and the Ultima can shoot back on the next tick.
    """
    for ultima_id, target in shots.items():
        order = orders.get(ultima_id)
        if order is None or isinstance(order, Move):
            orders[ultima_id] = shoot_while(order, target)
    return orders


class FightRule:
    def __init__(self, driver, flee_hp: int = FLEE_HP, attack_on_sight: bool = False):
        self.driver = driver
        self.flee_hp = flee_hp
        self.attack_on_sight = attack_on_sight
        self.enemy = {}             # own Ultima id -> enemy it is fighting
        self.chasing = {}           # own Ultima id -> (enemy id, ticks of chase left); attacker only
        self.leaving_work = set()   # own Ultimas taken off their work this tick (fleeing or chasing)
        self.shots = {}             # own Ultima id -> enemy to shoot this tick, plan order kept

    def forget(self, ultima_id) -> None:
        self.enemy.pop(ultima_id, None)
        self.chasing.pop(ultima_id, None)

    def orders(self, view) -> dict:
        """Orders that replace the plan this tick (fleeing, repairing or chasing).

        Shots for Ultimas that keep their plan are left in self.shots; the
        brain adds them to its orders with add_shots.
        """
        self.leaving_work = set()
        self.shots = {}
        orders = {}
        for ultima in view.ultimas:
            if self.must_flee(ultima):
                self.forget(ultima.id)
                if not standing_at(ultima, view.vault_node):
                    self.leaving_work.add(ultima.id)
                    orders[ultima.id] = self.flee_order(view, ultima)
                    continue
            if standing_at(ultima, view.vault_node) and ultima.hp < rules.MAX_HP:
                orders[ultima.id] = None            # repairing
                continue
            enemy = self.current_enemy(ultima)
            sighting = self.chased_enemy(view, ultima, enemy) if self.attack_on_sight else None
            if sighting is not None:
                self.leaving_work.add(ultima.id)
                orders[ultima.id] = self.chase_order(view, ultima, enemy, sighting)
                continue
            if enemy is not None and can_shoot(ultima):
                self.shots[ultima.id] = enemy
        return orders

    def must_flee(self, ultima) -> bool:
        return ultima.hp <= self.flee_hp or ultima.ammo == 0

    def flee_order(self, view, ultima):
        """Drive home, and shoot back on the way at a shooter still in line of fire."""
        order = self.driver.move_to(view, ultima, view.vault_node)
        shooters = [enemy for enemy in ultima.shot_by if enemy in ultima.targets]
        if shooters and can_shoot(ultima):
            return shoot_while(order, shooters[0])
        return order

    def current_enemy(self, ultima) -> str | None:
        """The enemy to shoot at, or None when this Ultima is not in a fight."""
        shooters_in_sight = [enemy for enemy in ultima.shot_by if enemy in ultima.targets]
        if shooters_in_sight:
            self.enemy[ultima.id] = shooters_in_sight[0]
        elif self.attack_on_sight and ultima.id not in self.enemy and ultima.targets:
            self.enemy[ultima.id] = ultima.targets[0]
        enemy = self.enemy.get(ultima.id)
        if enemy is not None and enemy not in ultima.targets:
            self.enemy.pop(ultima.id)           # it left line of fire, or died
            return None
        return enemy

    def chased_enemy(self, view, ultima, enemy):
        """Test attacker: the sighting of the enemy it is chasing, or None if it chases no one.

        A chase starts or restarts whenever an enemy is in line of fire, and
        ends when the enemy is lost from sight or after CHASE_TICKS.
        """
        if enemy is not None:
            self.chasing[ultima.id] = (enemy, CHASE_TICKS)
        if ultima.id not in self.chasing:
            return None
        target, ticks_left = self.chasing[ultima.id]
        sighting = next((e for e in view.enemies if e.id == target), None)
        if sighting is None or ticks_left == 0:
            self.chasing.pop(ultima.id)
            return None
        self.chasing[ultima.id] = (target, ticks_left - 1)
        return sighting

    def chase_order(self, view, ultima, enemy, sighting):
        """Drive towards the intersection the enemy is heading to, shooting when it can."""
        goal = heading_to(sighting)
        if standing_at(ultima, goal) or goal not in view.known_map:
            order = None                        # hold the spot: it comes this way, or no known road
        else:
            order = self.driver.move_to(view, ultima, goal)
        if enemy is not None and can_shoot(ultima):
            return shoot_while(order, enemy)
        return order
