"""Frontier exploration split among teammates (shared base).

The frontier is the border between what a bank has seen and what it has
not: the far ends of known streets that no own Ultima has seen yet. Driving
to one shows the ground around it, which reveals new streets, and with them
new frontier spots further out.

Splitting: each exploring Ultima gets its own frontier target, the nearest
by driving that is not close to a teammate's target, so the 4 Ultimas fan
out instead of following each other.

Memory lasts the whole week (one explorer object per bank).
"""

from brains.astar import nearest_match
from engine.actions import Move
from engine.geometry import distance, node_xy

# Teammates' targets must be at least this many vision ranges apart.
TARGET_SPACING_SHARE = 2


def heading_to(ultima) -> int:
    """The intersection an Ultima is at, or driving towards."""
    return ultima.node if ultima.edge is None else ultima.edge[1]


def is_frontier(view, node) -> bool:
    """On a known street, but never seen by the bank."""
    return node not in view.known_nodes


class FrontierExplorer:
    def __init__(self):
        self.targets = {}           # Ultima id -> frontier spot it drives to
        self.routes = {}            # Ultima id -> route to that target
        self.stuck_at_size = {}     # Ultima id -> known map size when it found no frontier
        self.search_nodes = 0       # thinking cost: nodes used by route searches

    def far_from_teammates(self, view, node, ultima_id) -> bool:
        spacing = TARGET_SPACING_SHARE * view.vision_m
        here = node_xy(view.known_map, node)
        for other_id, target in self.targets.items():
            if other_id != ultima_id and distance(here, node_xy(view.known_map, target)) < spacing:
                return False
        return True

    def pick_target(self, view, ultima) -> None:
        """Nearest frontier spot by driving, away from teammates' targets if possible."""

        def spread_out(node):
            return is_frontier(view, node) and self.far_from_teammates(view, node, ultima.id)

        def any_frontier(node):
            return is_frontier(view, node)

        for wanted in (spread_out, any_frontier):
            result = nearest_match(view.known_map, heading_to(ultima), wanted)
            self.search_nodes += result.nodes_expanded
            if result.route is not None:
                self.targets[ultima.id] = result.route.path[-1]
                self.routes[ultima.id] = result.route.path
                return
        self.forget(ultima.id)
        # Nothing reachable to explore; searching again is pointless until
        # the bank learns new streets.
        self.stuck_at_size[ultima.id] = len(view.known_map)

    def forget(self, ultima_id) -> None:
        self.targets.pop(ultima_id, None)
        self.routes.pop(ultima_id, None)

    def needs_new_target(self, view, ultima) -> bool:
        target = self.targets.get(ultima.id)
        if target is None or not is_frontier(view, target):
            return True  # no target yet, or the bank has seen it by now
        # The Ultima left its route, for example when sent home at day end.
        return heading_to(ultima) not in self.routes[ultima.id]

    def orders(self, view, ultima_ids) -> dict:
        """Move orders that send these Ultimas exploring."""
        orders = {}
        for ultima in view.ultimas:
            if ultima.id not in ultima_ids:
                continue
            stuck = self.stuck_at_size.get(ultima.id) == len(view.known_map)
            if self.needs_new_target(view, ultima) and not stuck:
                self.pick_target(view, ultima)
            route = self.routes.get(ultima.id)
            if route is None:
                continue  # wait: no reachable frontier
            remaining = route[route.index(heading_to(ultima)):]
            orders[ultima.id] = Move(remaining)
        return orders
