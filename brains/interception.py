"""Hunter: predict a loaded rival's way home and find where to meet it first.

Prediction (the game rules, Hunter): a rival seen carrying cash is assumed to be
driving home, because vault locations are public. Its route is the shortest
drive on our known map from the intersection it is heading to, to its own
vault. Every brain drives this way (brains/driving.py: an Ultima always
carries on to the intersection it is heading to, then follows the shortest
route), so for a rival on its way home the guess is exact as long as it
uses streets we know.

Interception: one search from the hunter gives its driving time to every
intersection on that route. The meeting point is the first intersection on
the route that the hunter reaches no later than the rival, outside every
safe zone we know of (nobody can shoot there). First means furthest from
the rival's vault, which leaves the most road for the fight before the
rival reaches its own safe zone.

The brain reruns this every tick the rival is in sight, so a rival that
turns off its predicted route is followed. A rival out of sight can still be
met from a teammate's recent sighting (find_interception, ticks_since_seen).

Both searches count their nodes for the thinking cost metric.
"""

from dataclasses import dataclass

from brains.astar import astar, drive_lengths
from brains.driving import meters_to_heading
from brains.exploration import heading_to
from engine.geometry import distance, node_xy
from engine.layout import SAFE_ZONE_RADIUS_M
from engine.movement import speed_with_cargo

# The view only says empty, light (below 300) or heavy (300 or more). We
# take the middle of each range, with heavy up to the default cargo of 600.
CARGO_GUESS = {"empty": 0.0, "light": 150.0, "heavy": 450.0}


@dataclass(frozen=True)
class PredictedRoute:
    path: tuple[int, ...]          # intersections from the one it heads to, to its vault
    arrival_ticks: tuple[float, ...]   # ticks until it reaches each of them
    nodes_expanded: int


@dataclass(frozen=True)
class Interception:
    node: int                      # where to meet it
    hunter_ticks: float            # ticks until the hunter gets there
    rival_ticks: float             # ticks until the rival gets there
    route: PredictedRoute
    nodes_expanded: int            # both searches together


def guessed_speed(sighting) -> float:
    """The rival's speed with its guessed cargo.

    shortcut: assumes the rival bought no speed or cargo upgrades (we cannot
    see them); a faster rival reaches each point earlier than predicted, and
    the rerun every tick corrects the meeting point as it goes.
    """
    return speed_with_cargo(CARGO_GUESS[sighting.cargo_label])


def ticks_along(known_map, path, first_leg_m: float, speed: float) -> tuple[float, ...]:
    """Ticks to reach each intersection of path, first_leg_m away from the first one."""
    meters = first_leg_m
    ticks = [meters / speed]
    for start, end in zip(path, path[1:]):
        meters += min(data["length"] for data in known_map[start][end].values())
        ticks.append(meters / speed)
    return tuple(ticks)


def on_known_street(view, sighting) -> bool:
    """True if we know the street the rival is on (we may see it on a street we have not mapped)."""
    if sighting.edge is None:
        return sighting.node in view.known_map
    start, end, key = sighting.edge
    return view.known_map.has_edge(start, end, key)


def predict_route_home(view, sighting) -> PredictedRoute | None:
    """The rival's shortest drive home on our known map, or None if we know no such route."""
    start = heading_to(sighting)
    rival_vault = view.vault_nodes[sighting.bank]
    if not on_known_street(view, sighting):
        return None
    result = astar(view.known_map, start, rival_vault)
    if result.route is None:
        return None
    first_leg_m = meters_to_heading(view, sighting)
    ticks = ticks_along(view.known_map, result.route.path, first_leg_m, guessed_speed(sighting))
    return PredictedRoute(result.route.path, ticks, result.nodes_expanded)


def safe_zone_centers(view) -> list[tuple[float, float]]:
    """Vaults and shops we can place on our known map (unknown ones cannot be on our routes' ends)."""
    nodes = [node for node in (*view.vault_nodes, *view.shops) if node in view.known_map]
    return [node_xy(view.known_map, node) for node in nodes]


def in_a_safe_zone(view, node, zone_centers) -> bool:
    spot = node_xy(view.known_map, node)
    return any(distance(spot, center) <= SAFE_ZONE_RADIUS_M for center in zone_centers)


def hunter_ticks_to(view, hunter, nodes) -> tuple[dict, int]:
    """Ticks for the hunter to reach each of nodes, and the search nodes used."""
    start = heading_to(hunter)
    first_leg_m = meters_to_heading(view, hunter)
    speed = speed_with_cargo(hunter.cargo, hunter.cargo_capacity, hunter.top_speed)
    meters, expanded = drive_lengths(view.known_map, start, nodes)
    ticks = {node: (first_leg_m + drive) / speed for node, drive in meters.items()}
    return ticks, expanded


def find_interception(view, hunter, sighting, ticks_since_seen: float = 0.0,
                      route: PredictedRoute | None = None) -> Interception | None:
    """Where the hunter can meet this rival on its way home, or None if it cannot get there first.

    For a rival a teammate saw some ticks ago (the Hunter's sighting memory),
    ticks_since_seen moves the rival on along its predicted route, and the
    route predicted back then can be passed in instead of searching again.
    """
    searched_nodes = 0
    if route is None:
        route = predict_route_home(view, sighting)
        if route is None:
            return None
        searched_nodes = route.nodes_expanded
    hunter_ticks, hunter_nodes = hunter_ticks_to(view, hunter, route.path)
    nodes_expanded = searched_nodes + hunter_nodes
    zone_centers = safe_zone_centers(view)
    for node, arrival in zip(route.path, route.arrival_ticks):
        rival_ticks = arrival - ticks_since_seen     # below 0: it has already passed here
        if node not in hunter_ticks or in_a_safe_zone(view, node, zone_centers):
            continue
        if hunter_ticks[node] <= rival_ticks:
            return Interception(node, hunter_ticks[node], rival_ticks, route, nodes_expanded)
    return None
