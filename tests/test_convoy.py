"""Convoy part 2 check: the working courier and its meetings."""

import pytest

from brains.convoy import MIN_GAIN_TICKS, MIN_MEETING_CASH, Convoy, MeetingPlan
from brains.hunter import Hunter
from brains.meeting import MeetingPoint
from brains.planner import Planner
from engine import rules
from engine.geometry import distance, node_xy
from engine.runner import play_game
from engine.state import create_state_from_file
from engine.vision import learn
from tests.test_fighting import view_of


def test_the_gain_is_the_collectors_saving_minus_the_couriers_detour():
    plan = MeetingPlan(MeetingPoint(7, 12.0, 20.0), home=60.0, saved=39.0, detour=15.0)
    assert plan.point.ticks == 20.0 and plan.gain == 24.0


def test_the_wait_spot_is_the_known_intersection_nearest_the_middle_of_the_atms():
    state = create_state_from_file(11)
    learn(state, state.banks[0].knowledge, list(state.graph.nodes))
    view = view_of(state, 0)
    brain = Convoy()
    atms = [atm.node for atm in state.banks[0].atms[:5]]
    for atm in atms:
        brain.learner.low[atm] = rules.FILL_RATE_MIN
    spot = brain.wait_spot_for(view)
    spots = [node_xy(state.graph, atm) for atm in atms]
    middle = (sum(x for x, _ in spots) / 5, sum(y for _, y in spots) / 5)
    nearest = min(distance(node_xy(state.graph, node), middle) for node in state.graph.nodes)
    assert distance(node_xy(state.graph, spot), middle) == pytest.approx(nearest)
    assert Convoy().wait_spot_for(view) == view.vault_node      # no ATMs known yet: home


def week(layout):
    state = create_state_from_file(layout)
    convoy = Convoy()
    play_game(state, [convoy, Hunter(), Planner(), Planner(), Planner()])
    return state, convoy


@pytest.mark.parametrize("layout", [1, 21])
def test_a_full_week_of_meetings(layout):
    state, convoy = week(layout)
    courier = state.banks[0].ultimas[-1].id
    assert convoy.courier_id == courier and convoy.scout_id == state.banks[0].ultimas[-2].id
    handovers = [e for e in state.events if e["type"] == "handover"]
    assert handovers and all(e["receiver"] == courier and e["ultima"].startswith("B0-") for e in handovers)
    assert all(e["amount"] >= MIN_MEETING_CASH for e in handovers)
    meetings = [d for d in convoy.decisions if d["how"] == "meets the courier"]
    assert all(d["saved"] - d["detour"] >= MIN_GAIN_TICKS for d in meetings)
    assert convoy.stats["handovers"] == len(handovers)
    assert convoy.stats["meetings"] == convoy.stats["handovers"] + convoy.stats["given up"]
    assert convoy.meeting_nodes > 0
    courier_collects = [e for e in state.events if e["type"] == "collect" and e["ultima"] == courier]
    assert courier_collects                                   # a working courier
    day_end_losses = [e for e in state.events if e["type"] == "day_end_loss" and e["ultima"].startswith("B0-")]
    assert sum(e["amount"] for e in day_end_losses) < 300     # handed cash still gets home
