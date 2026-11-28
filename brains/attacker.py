"""Attacker: a test brain only, never one of the 5 compared brains.

It is the Planner, plus one change: its Ultimas shoot any enemy in line of
fire (attack on sight), instead of only shooting back. The Planner and
Greedy never start fights, so without it there would be no fights to test
the default fight rule with before the stage 6 brains exist. Used in tests
and at Gate B.
"""

from brains.fighting import FightRule
from brains.planner import Planner


class Attacker(Planner):
    name = "Attacker"

    def make_fight_rule(self) -> FightRule:
        return FightRule(self.driver, attack_on_sight=True)
