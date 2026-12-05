"""Convoy: where should two teammates meet to hand over cash? (the game rules, Convoy)

One search (Dijkstra) from each of the two Ultimas over the known map gives
the ticks each needs to reach every intersection, at the speed its cargo
allows, from where it is now (mid street it may drive on or turn around). Streets near rivals
seen lately count as slower (brains/danger.py), so meetings stay away
from them. The meeting point is the intersection where the later of the
two arrives soonest: that is when the handover can happen. Ties go to the
one the giver reaches sooner, so the one carrying cash drives less.

A search stops at max_ticks, so a meeting that could not happen before
then is never found. Every intersection taken from a search's open
list counts as one node (the Convoy's thinking cost).
"""

import heapq
from dataclasses import dataclass

from brains.driving import meters_to_heading
from brains.exploration import heading_to
from engine.movement import speed_with_cargo


@dataclass(frozen=True)
class MeetingPoint:
    node: int
    giver_ticks: float
    receiver_ticks: float

    @property
    def ticks(self) -> float:
        """When both are there: the later arrival."""
        return max(self.giver_ticks, self.receiver_ticks)


def travel_ticks(view, ultima, street_cost, max_ticks: float) -> tuple[dict, int]:
    """Ticks from the Ultima to every intersection reachable within max_ticks, and nodes used."""
    speed = speed_with_cargo(ultima.cargo, ultima.cargo_capacity, ultima.top_speed)
    graph = view.known_map
    best = {heading_to(ultima): meters_to_heading(view, ultima) / speed}
    if ultima.edge is not None:
        best[ultima.edge[0]] = ultima.progress_m / speed    # an Ultima may turn around mid street
    done = set()
    open_list = [(ticks, node) for node, ticks in best.items()]
    heapq.heapify(open_list)
    nodes = 0
    while open_list:
        ticks, node = heapq.heappop(open_list)
        if node in done:
            continue
        done.add(node)
        nodes += 1
        for neighbor in graph.successors(node):
            arrival = ticks + street_cost(graph, node, neighbor) / speed
            if arrival <= max_ticks and arrival < best.get(neighbor, float("inf")):
                best[neighbor] = arrival
                heapq.heappush(open_list, (arrival, neighbor))
    return {node: best[node] for node in done}, nodes


def soonest_meeting(giver_ticks: dict, receiver_ticks: dict) -> MeetingPoint | None:
    """The intersection both can reach where the later one arrives soonest, or None."""
    best = None
    for node in giver_ticks.keys() & receiver_ticks.keys():
        point = MeetingPoint(node, giver_ticks[node], receiver_ticks[node])
        if best is None or (point.ticks, point.giver_ticks, node) < (best.ticks, best.giver_ticks, best.node):
            best = point
    return best
