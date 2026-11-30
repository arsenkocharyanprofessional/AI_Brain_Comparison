"""Step 5.1 check: line of fire along streets, and safe zones.

The test spots are searched on the real 2 km map, so they are real streets:
a long straight street, a straight crossing, a corner and a curved street.
"""

import math
import random

import pytest

from engine import rules
from engine.geometry import distance, node_xy
from engine.line_of_fire import (in_line_of_fire, road_distance, safe_zone_centers,
                                 targets_in_line_of_fire)
from engine.state import Ultima, create_state_from_file
from engine.view import ultima_positions
from engine.vision import point_on_street, ultima_xy


@pytest.fixture(scope="module")
def state():
    return create_state_from_file(1)


def on_street(bank, edge, progress_m, number=0):
    return Ultima(f"B{bank}-U{number}", bank, edge[0], edge, progress_m)


def straightness(graph, edge) -> float:
    """Straight line between the street's ends divided by its length (1 = straight)."""
    start, end, _ = edge
    return distance(node_xy(graph, start), node_xy(graph, end)) / graph[start][end][edge[2]]["length"]


def away_from_safe_zones(state, node, margin_m=200) -> bool:
    return all(distance(node_xy(state.graph, node), c) > margin_m for c in safe_zone_centers(state))


def fires(state, a, b) -> bool:
    graph = state.graph
    zones = safe_zone_centers(state)
    a_xy, b_xy = ultima_xy(graph, a), ultima_xy(graph, b)
    forward = in_line_of_fire(graph, a, b, a_xy, b_xy, zones)
    backward = in_line_of_fire(graph, b, a, b_xy, a_xy, zones)
    assert forward == backward, "line of fire must work both ways"
    return forward


def straight_streets(state, min_length_m):
    graph = state.graph
    for start, end, key, length in graph.edges(keys=True, data="length"):
        edge = (start, end, key)
        if length >= min_length_m and straightness(graph, edge) > 0.995 and away_from_safe_zones(state, start):
            yield edge


def two_streets_at(state, angle_test):
    """Two straight streets of 30 m or more leaving one intersection at an angle that passes angle_test.

    Returns the two streets, both starting at that intersection.
    """
    graph = state.graph
    for node in graph.nodes:
        if not away_from_safe_zones(state, node):
            continue
        streets = [(node, n, k) for n in graph[node] for k in graph[node][n]
                   if graph[node][n][k]["length"] >= 30 and straightness(graph, (node, n, k)) > 0.995]
        for i, first in enumerate(streets):
            for second in streets[i + 1:]:
                if first[1] == second[1]:
                    continue
                a_xy = point_on_street(graph, first, 20)
                b_xy = point_on_street(graph, second, 20)
                if angle_test(distance(a_xy, b_xy) / 40):
                    return first, second
    raise AssertionError("no such crossing on the map")


def test_same_street_within_range(state):
    street = next(straight_streets(state, 80))
    assert fires(state, on_street(0, street, 10), on_street(1, street, 50))


def test_same_street_driving_the_other_way(state):
    graph = state.graph
    start, end, key = next(straight_streets(state, 80))
    twin = (end, start, min(graph[end][start]))
    length = graph[start][end][key]["length"]
    a = on_street(0, (start, end, key), 10)
    b = on_street(1, twin, length - 50)          # 50 m from start, seen from the other end
    assert road_distance(graph, a, b, 50) == pytest.approx(40)
    assert fires(state, a, b)


def test_same_street_too_far(state):
    street = next(straight_streets(state, rules.SHOT_RANGE_M + 30))
    assert not fires(state, on_street(0, street, 10), on_street(1, street, 10 + rules.SHOT_RANGE_M + 5))


def test_straight_crossing_over_two_streets(state):
    first, second = two_streets_at(state, lambda share: share > 0.99)
    a, b = on_street(0, first, 20), on_street(1, second, 20)
    assert road_distance(state.graph, a, b, 50) == pytest.approx(40)
    assert fires(state, a, b)


def test_corner_blocks(state):
    first, second = two_streets_at(state, lambda share: share < 0.8)
    assert not fires(state, on_street(0, first, 20), on_street(1, second, 20))


def test_curved_street_blocks(state):
    graph = state.graph
    for start, end, key, length in graph.edges(keys=True, data="length"):
        edge = (start, end, key)
        if length < 60 or not away_from_safe_zones(state, start):
            continue
        a, b = on_street(0, edge, 5), on_street(1, edge, 45)
        if distance(ultima_xy(graph, a), ultima_xy(graph, b)) < 0.9 * 40:
            assert not fires(state, a, b)
            return
    raise AssertionError("no curved street on the map")


def test_safe_zone_blocks(state):
    graph = state.graph
    vault = state.banks[0].vault.node
    street = next((vault, n, k) for n in graph[vault] for k in graph[vault][n])
    inside = Ultima("B0-U0", 0, vault)            # parked at its vault
    enemy = on_street(1, street, min(20, graph[vault][street[1]][street[2]]["length"]))
    assert not fires(state, inside, enemy)


def test_road_is_never_shorter_than_straight_line(state):
    graph = state.graph
    rng = random.Random(5)
    edges = list(graph.edges(keys=True, data="length"))
    checked = 0
    while checked < 200:
        (s1, e1, k1, l1), (s2, e2, k2, l2) = rng.sample(edges, 2)
        a = on_street(0, (s1, e1, k1), rng.uniform(0, l1))
        b = on_street(1, (s2, e2, k2), rng.uniform(0, l2))
        road = road_distance(graph, a, b, 50)
        if road == math.inf:
            continue
        assert road >= distance(ultima_xy(graph, a), ultima_xy(graph, b)) - 1.0
        assert road == pytest.approx(road_distance(graph, b, a, 50))
        checked += 1


def test_targets_list_only_rivals_and_is_symmetric(state):
    street = next(straight_streets(state, 80))
    bank0, bank1 = state.banks[0], state.banks[1]
    saved = (bank0.ultimas[:], bank1.ultimas[:])
    bank0.ultimas[:] = [on_street(0, street, 10, 0), on_street(0, street, 20, 1)]
    bank1.ultimas[:] = [on_street(1, street, 40, 0)]
    try:
        targets = targets_in_line_of_fire(state, ultima_positions(state))
    finally:
        bank0.ultimas[:], bank1.ultimas[:] = saved
    assert targets["B0-U0"] == ("B1-U0",)
    assert targets["B0-U1"] == ("B1-U0",)
    assert set(targets["B1-U0"]) == {"B0-U0", "B0-U1"}
