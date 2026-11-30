"""Streets near rivals seen lately cost more in a route search (Strategist and Convoy).

The bank remembers where each rival Ultima was last seen, for
DANGER_MEMORY_TICKS. A street whose end lies within DANGER_RADIUS_M of
such a spot costs its length x (1 + weight x danger), where danger (0 to 1)
is how dangerous the brain thinks that rival's bank is. The cost is never
below the length, so A*'s straight line guide stays a lower bound.
"""

from brains.astar import street_length
from brains.fill_rates import global_tick
from engine import rules
from engine.geometry import distance, node_xy

DANGER_MEMORY_TICKS = 60      # how long a sighting keeps streets dangerous
DANGER_RADIUS_M = rules.VISION_M


class DangerMap:
    def __init__(self, bank_danger, weight: float):
        """bank_danger(bank) -> 0 to 1; weight: how much a fully dangerous street costs extra."""
        self.bank_danger = bank_danger
        self.weight = weight
        self.spots = {}             # rival id -> (where it was seen, week tick, its bank)
        self.dangers = []           # (where, danger 0 to 1), worked out once per tick from spots

    def remember(self, view) -> None:
        now = global_tick(view)
        for enemy in view.enemies:
            self.spots[enemy.id] = (enemy.xy, now, enemy.bank)
        for rival_id in [r for r, (_, seen, _) in self.spots.items() if now - seen > DANGER_MEMORY_TICKS]:
            del self.spots[rival_id]
        self.dangers = [(xy, self.bank_danger(bank)) for xy, _, bank in self.spots.values()]

    def clear(self) -> None:
        self.spots.clear()
        self.dangers = []

    def street_cost(self, graph, start: int, end: int) -> float:
        """Route search cost: the street's length, raised when it leads near a dangerous sighting."""
        end_xy = node_xy(graph, end)
        near = [danger for xy, danger in self.dangers if distance(xy, end_xy) <= DANGER_RADIUS_M]
        return street_length(graph, start, end) * (1 + self.weight * max(near, default=0.0))
