"""What a brain can tell an Ultima to do in one tick. One action per tick;
the only combination allowed is shooting while driving (Shoot with a path).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Move:
    """Drive along this path of intersections, as far as speed allows.

    The first node must be the end of the street the Ultima is on (or its
    start, to turn around). When standing at an
    intersection, the first node is the next intersection to drive to (a
    path that starts with the current intersection is also accepted).
    Brains may send the whole remaining route every tick.
    """

    path: tuple[int, ...]


@dataclass(frozen=True)
class Collect:
    """Take cash from the own ATM the Ultima is standing at (the tick's action)."""


@dataclass(frozen=True)
class Shoot:
    """Shoot this enemy Ultima (by id). It must be in line of fire, the shooter
    needs ammo and must have finished reloading.

    path: where to drive in the same tick, as in Move (empty: stand still).
    The shot is fired first, from where both stood at the start of the tick.
    """

    target: str
    path: tuple[int, ...] = ()


@dataclass(frozen=True)
class Buy:
    """Buy the next tier of this upgrade at the shop the Ultima stands at
    ("speed", "cargo", "armor", "firepower" or "ammo")."""

    upgrade: str


@dataclass(frozen=True)
class Handover:
    """Give all carried cash that fits to this teammate (by id), if it is within
    HANDOVER_RANGE_M (straight line, start of tick positions). The giver's action
    for the tick; the receiver can still do anything else in the same tick."""

    receiver: str
