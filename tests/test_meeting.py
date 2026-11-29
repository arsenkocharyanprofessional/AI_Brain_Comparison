"""Convoy part 2 check: the meeting point search."""

from types import SimpleNamespace

import networkx as nx
import pytest

from brains.astar import astar, street_length
from brains.danger import DangerMap
from brains.meeting import MeetingPoint, soonest_meeting, travel_ticks
from engine import rules
from engine.geometry import node_xy
from engine.state import create_state_from_file


def test_the_later_arrival_decides_and_ties_favour_the_giver():
    giver = {1: 5.0, 2: 9.0, 3: 12.0}
    receiver = {1: 20.0, 2: 9.0, 3: 3.0, 4: 1.0}
    assert soonest_meeting(giver, receiver) == MeetingPoint(2, 9.0, 9.0)     # max 20, 9, 12
    assert soonest_meeting({1: 4.0, 2: 2.0}, {1: 6.0, 2: 6.0}).node == 2      # same time: the giver drives less
    assert soonest_meeting({1: 1.0}, {2: 1.0}) is None                        # no intersection both reach


def standing(node):
    return SimpleNamespace(node=node, edge=None, progress_m=0.0, cargo=0.0,
                           cargo_capacity=rules.CARGO_CAPACITY, top_speed=rules.SPEED_M_PER_TICK)


@pytest.fixture(scope="module")
def view():
    state = create_state_from_file(1)
    return SimpleNamespace(known_map=state.graph)


def test_travel_ticks_are_shortest_drives_at_speed(view):
    graph = view.known_map
    start = next(iter(graph.nodes))
    ticks, nodes = travel_ticks(view, standing(start), street_length, max_ticks=1e9)
    assert nodes == len(ticks) == len(nx.node_connected_component(graph.to_undirected(), start))
    for goal in list(ticks)[::400]:
        meters = astar(graph, start, goal).route.length_m
        assert ticks[goal] == pytest.approx(meters / rules.SPEED_M_PER_TICK)


def test_a_search_stops_at_its_limit(view):
    start = next(iter(view.known_map.nodes))
    ticks, _ = travel_ticks(view, standing(start), street_length, max_ticks=20)
    assert ticks and max(ticks.values()) <= 20


def test_streets_near_a_rival_count_as_slower(view):
    graph = view.known_map
    start = next(iter(graph.nodes))
    plain, _ = travel_ticks(view, standing(start), street_length, max_ticks=60)
    danger = DangerMap(lambda bank: 1.0, weight=2.0)
    far_node = max(plain, key=plain.get)
    danger.dangers = [(node_xy(graph, far_node), 1.0)]
    careful, _ = travel_ticks(view, standing(start), danger.street_cost, max_ticks=1e9)
    assert careful[far_node] > plain[far_node]
    assert careful[start] == plain[start] == 0
