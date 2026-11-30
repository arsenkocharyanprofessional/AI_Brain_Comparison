"""Hunter part 1 check: predicting a loaded rival's way home and where to meet it."""

import random
from types import SimpleNamespace

import networkx as nx
import pytest

from brains.interception import CARGO_GUESS, find_interception, predict_route_home
from engine import rules
from engine.geometry import distance, node_xy, to_lonlat
from engine.layout import SAFE_ZONE_RADIUS_M
from engine.movement import speed_with_cargo
from engine.state import create_state_from_file
from engine.vision import learn
from tests.test_fighting import view_of

HEAVY_SPEED = speed_with_cargo(CARGO_GUESS["heavy"])     # 27.125 m per tick
EMPTY_SPEED = rules.SPEED_M_PER_TICK                     # 35


# A hand made scene: a straight main road with a side road.
#
#   0 --- 1 --- 2 --- 3 --- 4 --- 5 --- 6 --- 7 --- 8 --- 9 --- 10 (rival vault)
#   (200 m between neighbours)       |
#                                    | 600 m
#                                    20 (hunter)

def add_street(graph, a, b):
    length = distance(node_xy(graph, a), node_xy(graph, b))
    graph.add_edge(a, b, 0, length=length)
    graph.add_edge(b, a, 0, length=length)


def scene_map():
    graph = nx.MultiDiGraph()
    for node in range(11):
        lon, lat = to_lonlat(200 * node, 0)
        graph.add_node(node, x=lon, y=lat)
    lon, lat = to_lonlat(1000, -600)
    graph.add_node(20, x=lon, y=lat)
    for node in range(10):
        add_street(graph, node, node + 1)
    add_street(graph, 5, 20)
    return graph


def scene_view(shops=()):
    # Bank 0 is the hunter's (its vault far away, off this map); bank 1 owns node 10.
    return SimpleNamespace(known_map=scene_map(), vault_nodes=(99, 10), shops=frozenset(shops))


def rival_at(node, cargo_label="heavy", edge=None, progress_m=0.0):
    return SimpleNamespace(id="B1-U0", bank=1, node=node, edge=edge, progress_m=progress_m,
                           cargo_label=cargo_label)


def hunter_at(node, cargo=0.0, edge=None, progress_m=0.0):
    return SimpleNamespace(node=node, edge=edge, progress_m=progress_m, cargo=cargo,
                           cargo_capacity=rules.CARGO_CAPACITY, top_speed=rules.SPEED_M_PER_TICK)


def test_route_home_is_the_road_to_its_vault_timed_at_heavy_speed():
    route = predict_route_home(scene_view(), rival_at(1))
    assert route.path == tuple(range(1, 11))
    assert route.arrival_ticks[0] == 0
    assert route.arrival_ticks[4] == pytest.approx(800 / HEAVY_SPEED)


def test_mid_street_the_route_starts_where_it_is_heading():
    # On street 1 to 2, 50 m driven: 150 m left before intersection 2.
    route = predict_route_home(scene_view(), rival_at(1, edge=(1, 2, 0), progress_m=50))
    assert route.path[0] == 2
    assert route.arrival_ticks[0] == pytest.approx(150 / HEAVY_SPEED)


def test_meets_at_the_first_crossing_it_reaches_first():
    # Hunter to 5: 600 m / 35 = 17.1 ticks; rival to 5: 800 m / 27.1 = 29.5 ticks.
    # Crossing 4 is earlier on the route, but there the rival wins: 22.1 against 22.9.
    meeting = find_interception(scene_view(), hunter_at(20), rival_at(1))
    assert meeting.node == 5
    assert meeting.hunter_ticks == pytest.approx(600 / EMPTY_SPEED)
    assert meeting.rival_ticks == pytest.approx(800 / HEAVY_SPEED)


def test_a_light_rival_is_faster_so_the_meeting_is_later():
    # Light (150) drives 32.4 m per tick: it reaches 5 in 24.7 ticks, still after the hunter.
    meeting = find_interception(scene_view(), hunter_at(20), rival_at(1, cargo_label="light"))
    assert meeting.node == 5
    assert meeting.rival_ticks == pytest.approx(800 / speed_with_cargo(CARGO_GUESS["light"]))


def test_skips_crossings_inside_a_safe_zone():
    # A shop at 5: no shooting there, so the next crossing, 6, is chosen.
    meeting = find_interception(scene_view(shops={5}), hunter_at(20), rival_at(1))
    assert meeting.node == 6
    assert meeting.hunter_ticks == pytest.approx(800 / EMPTY_SPEED)


def test_never_meets_inside_the_rival_vault_safe_zone():
    # Rival one street from home: the only crossing left is its vault (safe).
    assert find_interception(scene_view(), hunter_at(20), rival_at(9)) is None


def test_no_meeting_when_the_hunter_is_too_far_behind():
    assert find_interception(scene_view(), hunter_at(0), rival_at(7, edge=(7, 8, 0))) is None


def test_no_prediction_on_a_street_we_do_not_know():
    rival = rival_at(1, edge=(1, 30, 0), progress_m=10)
    assert predict_route_home(scene_view(), rival) is None


def test_no_prediction_when_its_vault_is_not_on_our_map():
    view = scene_view()
    view.known_map.remove_node(10)
    assert predict_route_home(view, rival_at(1)) is None


def test_counts_search_nodes():
    meeting = find_interception(scene_view(), hunter_at(20), rival_at(1))
    assert meeting.nodes_expanded >= meeting.route.nodes_expanded > 0


# Brute force check on the real maps: the same answer from plain shortest
# paths on the full map, trying every crossing on the route.

def brute_force_meeting(graph, zone_nodes, hunter_node, rival_node, rival_vault, rival_speed):
    path = nx.shortest_path(graph, rival_node, rival_vault, weight="length")
    rival_m = nx.single_source_dijkstra_path_length(graph, rival_node, weight="length")
    hunter_m = nx.single_source_dijkstra_path_length(graph, hunter_node, weight="length")
    centers = [node_xy(graph, node) for node in zone_nodes]
    for node in path:
        spot = node_xy(graph, node)
        if any(distance(spot, center) <= SAFE_ZONE_RADIUS_M for center in centers):
            continue
        if hunter_m[node] / EMPTY_SPEED <= rival_m[node] / rival_speed:
            return node
    return None


@pytest.mark.parametrize("layout_number", [1, 11, 21])
def test_matches_brute_force_on_real_maps(layout_number):
    state = create_state_from_file(layout_number)
    learn(state, state.banks[0].knowledge, list(state.graph.nodes))
    view = view_of(state, 0)
    zone_nodes = [*view.vault_nodes, *view.shops]
    assert view.shops == frozenset(shop.node for shop in state.shops)
    rng = random.Random(layout_number)
    nodes = sorted(state.graph.nodes)
    met = 0
    for _ in range(200):
        rival = rival_at(rng.choice(nodes), cargo_label=rng.choice(["light", "heavy"]))
        rival.bank = rng.randint(1, 4)
        hunter = hunter_at(rng.choice(nodes))
        meeting = find_interception(view, hunter, rival)
        expected = brute_force_meeting(state.graph, zone_nodes, hunter.node, rival.node,
                                       view.vault_nodes[rival.bank],
                                       speed_with_cargo(CARGO_GUESS[rival.cargo_label]))
        assert (meeting.node if meeting else None) == expected
        met += meeting is not None
    assert 20 < met < 180       # both outcomes are really tested


def test_a_rival_seen_earlier_has_driven_on():
    # Seen at 1 fifteen ticks ago: it would now reach 5 in 14.5 ticks (hunter 17.1) and
    # 6 in 21.9 (hunter 22.9), so the first crossing the hunter wins is 7 (29.2 against 28.6).
    meeting = find_interception(scene_view(), hunter_at(20), rival_at(1), ticks_since_seen=15)
    assert meeting.node == 7
    assert meeting.rival_ticks == pytest.approx(1200 / HEAVY_SPEED - 15)


def test_a_known_route_is_not_searched_again():
    route = predict_route_home(scene_view(), rival_at(1))
    meeting = find_interception(scene_view(), hunter_at(20), rival_at(1), route=route)
    assert meeting.node == 5
    searched_again = find_interception(scene_view(), hunter_at(20), rival_at(1))
    assert searched_again.nodes_expanded == route.nodes_expanded + meeting.nodes_expanded
