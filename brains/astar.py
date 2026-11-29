"""Route search on a bank's known map (shared base, used by every brain).

astar: the shortest drive between two intersections using only known
streets. The guide (heuristic) is the straight line distance to the goal,
which never overestimates the real drive, so the route found is always a
shortest one.

nearest_match: the closest intersection, by driving, that passes a test
(for example "is on the unexplored edge"). It is the same search without a
guide (Dijkstra), stopping at the first match.

drive_lengths: driving distances from one spot to several others (Dijkstra,
stopping once all of them are reached).

Every search counts its nodes: one node is one intersection taken from the
open list and expanded. These counts feed the thinking cost metric.
"""

import heapq
from dataclasses import dataclass

from engine.geometry import distance, node_xy

# Map lengths come from OpenStreetMap and positions from our flat meters, so
# a few streets are up to 0.16% shorter than the straight line between their
# ends. Scaling the guide down keeps it a true lower bound on every street
# (tests/test_astar.py checks this on all 3 maps).
GUIDE_SCALE = 0.998


@dataclass(frozen=True)
class Route:
    path: tuple[int, ...]     # intersections from start to goal, both included
    length_m: float           # meters (the total cost, when a brain passes its own street_cost)


@dataclass(frozen=True)
class SearchResult:
    route: Route | None       # None when the goal cannot be reached on known streets
    nodes_expanded: int


def street_length(graph, start: int, end: int) -> float:
    """Length of the shortest street from start to end (parallel streets exist)."""
    return min(data["length"] for data in graph[start][end].values())


def rebuild_path(came_from: dict, goal: int) -> tuple[int, ...]:
    path = [goal]
    while path[-1] in came_from:
        path.append(came_from[path[-1]])
    return tuple(reversed(path))


def require_on_map(graph, start: int) -> None:
    if start not in graph:
        raise ValueError(f"Route search must start on the known map; {start} is not on it")


def search(graph, start: int, is_goal, guide, street_cost=street_length) -> SearchResult:
    """Best first search shared by astar and nearest_match.

    street_cost(graph, start, end): what driving one street costs, its length
    unless a brain adds more (never less, so the guide stays a lower bound).
    """
    require_on_map(graph, start)
    best_known = {start: 0.0}       # shortest drive found so far to each intersection
    came_from = {}
    done = set()
    # Entries are (estimated total, order added, node); the order makes ties
    # break the same way every run, so games stay deterministic.
    open_list = [(guide(start), 0, start)]
    added = 1
    expanded = 0

    while open_list:
        _, _, node = heapq.heappop(open_list)
        if node in done:
            continue  # an older, longer entry for a node already finished
        if is_goal(node):
            route = Route(rebuild_path(came_from, node), best_known[node])
            return SearchResult(route, expanded)
        done.add(node)
        expanded += 1
        for neighbor in graph.successors(node):
            if neighbor in done:
                continue
            drive = best_known[node] + street_cost(graph, node, neighbor)
            if drive < best_known.get(neighbor, float("inf")):
                best_known[neighbor] = drive
                came_from[neighbor] = node
                heapq.heappush(open_list, (drive + guide(neighbor), added, neighbor))
                added += 1

    return SearchResult(None, expanded)


def astar(graph, start: int, goal: int, street_cost=street_length) -> SearchResult:
    """Cheapest route from start to goal; with street_cost left as is, the shortest."""
    require_on_map(graph, start)
    if goal not in graph:
        return SearchResult(None, 0)  # for example a rival vault not seen yet
    goal_xy = node_xy(graph, goal)

    def guide(node: int) -> float:
        return GUIDE_SCALE * distance(node_xy(graph, node), goal_xy)

    return search(graph, start, lambda node: node == goal, guide, street_cost)


def nearest_match(graph, start: int, is_match) -> SearchResult:
    """Route to the closest intersection (by driving) where is_match(node) is True."""
    return search(graph, start, is_match, lambda node: 0.0)


def drive_lengths(graph, start: int, targets) -> tuple[dict, int]:
    """Shortest drive in meters from start to each reachable target, and nodes used.

    Targets that cannot be reached on the known map are left out.
    """
    require_on_map(graph, start)
    still_wanted = set(targets)
    found = {}
    best_known = {start: 0.0}
    done = set()
    open_list = [(0.0, start)]
    expanded = 0
    while open_list and still_wanted:
        drive, node = heapq.heappop(open_list)
        if node in done:
            continue
        done.add(node)
        expanded += 1
        if node in still_wanted:
            found[node] = drive
            still_wanted.discard(node)
        for neighbor in graph.successors(node):
            new_drive = drive + street_length(graph, node, neighbor)
            if neighbor not in done and new_drive < best_known.get(neighbor, float("inf")):
                best_known[neighbor] = new_drive
                heapq.heappush(open_list, (new_drive, neighbor))
    return found, expanded
