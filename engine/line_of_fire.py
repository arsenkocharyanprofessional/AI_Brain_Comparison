"""Line of fire: when one Ultima may shoot another (the game rules, Shooting).

A shot is allowed only along streets:
* the road path between the two Ultimas is at most SHOT_RANGE_M (75 m),
  over any number of streets,
* the straight line between them is at least LINE_OF_FIRE_STRAIGHTNESS
  (0.95) of that road path, so corners and curved streets block the shot,
* neither of them is inside a safe zone (100 m around every vault and shop).

Line of fire works both ways: if A can shoot B, then B can shoot A.
The engine works it out once per tick on the full map, and each bank's view
lists, for every own Ultima, the enemies it can shoot right now.
"""

import math

import networkx as nx

from engine import rules
from engine.geometry import distance, node_xy
from engine.layout import SAFE_ZONE_RADIUS_M
from engine.movement import street_length


# Road distance between two Ultimas

def street_ends(graph, ultima) -> list[tuple[int, float]]:
    """The intersections an Ultima can reach first, with the meters to each.

    At an intersection that is the intersection itself; mid street it is
    both ends of the street.
    """
    if ultima.edge is None:
        return [(ultima.node, 0.0)]
    start, end, _ = ultima.edge
    length = street_length(graph, ultima.edge)
    return [(start, ultima.progress_m), (end, length - ultima.progress_m)]


def same_street_gap(graph, a, b) -> float | None:
    """Meters between two Ultimas on the same street, or None if they are not.

    The street may be stored once per direction, so b can be on its twin,
    driving the other way.
    """
    if a.edge is None or b.edge is None:
        return None
    a_start, a_end, _ = a.edge
    b_start, b_end, _ = b.edge
    if a.edge == b.edge:
        return abs(a.progress_m - b.progress_m)
    length = street_length(graph, a.edge)
    reversed_direction = (b_start, b_end) == (a_end, a_start)
    if reversed_direction and abs(street_length(graph, b.edge) - length) < 0.01:
        b_from_a_start = length - b.progress_m
        return abs(a.progress_m - b_from_a_start)
    return None


def road_distance(graph, a, b, limit_m: float) -> float:
    """Shortest road path in meters between two Ultimas; math.inf if longer than limit_m."""
    best = same_street_gap(graph, a, b)
    if best is None:
        best = math.inf
    b_ends = street_ends(graph, b)
    for a_node, a_meters in street_ends(graph, a):
        if a_meters > limit_m:
            continue
        reachable = nx.single_source_dijkstra_path_length(
            graph, a_node, cutoff=limit_m - a_meters, weight="length")
        for b_node, b_meters in b_ends:
            if b_node in reachable:
                best = min(best, a_meters + reachable[b_node] + b_meters)
    return best if best <= limit_m else math.inf


# The rule

def safe_zone_centers(state) -> list[tuple[float, float]]:
    nodes = [bank.vault.node for bank in state.banks] + [shop.node for shop in state.shops]
    return [node_xy(state.graph, node) for node in nodes]


def in_safe_zone(xy, zone_centers) -> bool:
    return any(distance(xy, center) <= SAFE_ZONE_RADIUS_M for center in zone_centers)


def in_line_of_fire(graph, a, b, a_xy, b_xy, zone_centers) -> bool:
    straight_m = distance(a_xy, b_xy)
    if straight_m > rules.SHOT_RANGE_M:
        return False  # the road is never shorter than the straight line
    if in_safe_zone(a_xy, zone_centers) or in_safe_zone(b_xy, zone_centers):
        return False
    road_m = road_distance(graph, a, b, rules.SHOT_RANGE_M)
    if road_m == math.inf:
        return False
    if road_m == 0:
        return True  # same spot
    return straight_m >= rules.LINE_OF_FIRE_STRAIGHTNESS * road_m


def targets_in_line_of_fire(state, positions) -> dict[str, tuple[str, ...]]:
    """For every Ultima id, the ids of enemies it can shoot right now.

    positions: every Ultima's spot in meters (engine/view.py, ultima_positions).
    """
    zone_centers = safe_zone_centers(state)
    ultimas = [ultima for bank in state.banks for ultima in bank.ultimas if not ultima.is_dead]
    targets = {ultima.id: [] for bank in state.banks for ultima in bank.ultimas}
    for i, a in enumerate(ultimas):
        for b in ultimas[i + 1:]:
            if a.bank == b.bank:
                continue
            if in_line_of_fire(state.graph, a, b, positions[a.id], positions[b.id], zone_centers):
                targets[a.id].append(b.id)
                targets[b.id].append(a.id)
    return {ultima_id: tuple(found) for ultima_id, found in targets.items()}
