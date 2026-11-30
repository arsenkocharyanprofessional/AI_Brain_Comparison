"""Driving an Ultima to a chosen spot along the shortest known route (shared base).

The route is found once with A* and kept. Each tick the Ultima gets the
rest of that route. A new route is searched only when the goal changes or
the Ultima is no longer on its route (for example after the day end
teleport home).
"""

from brains.astar import astar, street_length
from brains.exploration import heading_to
from engine.actions import Move


def standing_at(ultima, node: int) -> bool:
    """True if the Ultima stands exactly at this intersection (not mid street)."""
    return ultima.edge is None and ultima.node == node


def meters_to_heading(view, ultima) -> float:
    """Meters left on the current street before reaching heading_to (0 at an intersection)."""
    if ultima.edge is None:
        return 0.0
    start, end, key = ultima.edge
    return view.known_map[start][end][key]["length"] - ultima.progress_m


class Driver:
    def __init__(self, street_cost=street_length):
        """street_cost: what a street costs to drive (brains/astar.py); the Strategist adds danger."""
        self.street_cost = street_cost
        self.routes = {}            # Ultima id -> route (intersections) it follows
        self.search_nodes = 0       # thinking cost: A* nodes

    def move_to(self, view, ultima, goal: int) -> Move | None:
        """Move order towards goal, or None if no known route leads there."""
        here = heading_to(ultima)
        route = self.routes.get(ultima.id)
        if route is None or route[-1] != goal or here not in route:
            result = astar(view.known_map, here, goal, self.street_cost)
            self.search_nodes += result.nodes_expanded
            if result.route is None:
                self.routes.pop(ultima.id, None)
                return None
            route = result.route.path
            self.routes[ultima.id] = route
        return Move(route[route.index(here):])
