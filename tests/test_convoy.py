"""Convoy part 2 check: the working courier and its meetings."""

import math

import pytest

from brains.convoy import MIN_GAIN_TICKS, MIN_MEETING_CASH, Convoy, MeetingPlan
from brains.hunter import Hunter
from brains.meeting import MeetingPoint
from brains.planner import Planner
from engine import rules
from engine.actions import Move
from engine.game import play_tick
from engine.geometry import distance, node_xy
from engine.runner import play_game
from engine.shooting import damage, hit_chance
from engine.state import create_state_from_file
from engine.vision import learn
from tests.test_fighting import view_of
from tests.test_line_of_fire import on_street, straight_streets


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
    assert handovers and all(e["ultima"].startswith("B0-") for e in handovers)
    assert all(e["amount"] >= MIN_MEETING_CASH for e in handovers)
    meetings = [d for d in convoy.decisions if d["how"] == "meets the courier"]
    assert all(d["saved"] - d["detour"] >= MIN_GAIN_TICKS for d in meetings)
    assert convoy.stats["handovers"] + convoy.stats["rescue handovers"] == len(handovers)
    to_courier = [e for e in handovers if e["receiver"] == courier]
    assert len(to_courier) >= convoy.stats["handovers"]
    assert convoy.stats["meetings"] == convoy.stats["handovers"] + convoy.stats["given up"]
    assert convoy.meeting_nodes > 0
    courier_collects = [e for e in state.events if e["type"] == "collect" and e["ultima"] == courier]
    assert courier_collects                                   # a working courier
    day_end_losses = [e for e in state.events if e["type"] == "day_end_loss" and e["ultima"].startswith("B0-")]
    assert sum(e["amount"] for e in day_end_losses) < 300     # handed cash still gets home


# Cash rescue

def under_attack(helper_gap_m, cargo=300.0):
    """B0-U0 with cash, shot at last tick by B1-U0 25 m behind it; teammate B0-U1 helper_gap_m ahead."""
    state = create_state_from_file(1)
    street = next(straight_streets(state, 150))
    victim, helper = on_street(0, street, 40, number=0), on_street(0, street, 40 + helper_gap_m, number=1)
    rival = on_street(1, street, 15)
    victim.cargo, victim.shot_by = cargo, (rival.id,)
    state.banks[0].ultimas[0], state.banks[0].ultimas[1] = victim, helper
    state.banks[1].ultimas[0] = rival
    learn(state, state.banks[0].knowledge, list(state.graph.nodes))
    return state, victim, helper


def test_ticks_to_live_come_from_the_rules():
    state, victim, helper = under_attack(60)
    view = view_of(state, 0)
    own_victim = next(u for u in view.ultimas if u.id == victim.id)
    rival = next(e for e in view.enemies if e.id in own_victim.shot_by)
    # 7 hits at 15 damage, one shooter about 25 m away
    hits = math.ceil(own_victim.hp / damage(rules.FIREPOWER, own_victim.armor))
    assert hits == 7
    expected = rules.RELOAD_TICKS * hits / hit_chance(distance(own_victim.xy, rival.xy))
    assert Convoy().ticks_to_live(view, own_victim) == pytest.approx(expected)


def test_a_close_teammate_takes_the_cash_of_an_attacked_ultima():
    state, victim, helper = under_attack(60)
    brain = Convoy()
    for _ in range(4):
        orders = brain.decide(view_of(state, 0))
        play_tick(state, {u: o for u, o in orders.items() if u.startswith("B0-")})
        if helper.cargo > 0:
            break
    assert (victim.cargo, helper.cargo) == (0.0, 300.0)
    assert brain.stats["rescues"] == 1 and brain.stats["cash rescued"] == 300.0
    assert helper.id in brain.taking_home
    assert [d["how"] for d in brain.decisions][-2:] == ["calls for rescue", "is rescued"]
    orders = brain.decide(view_of(state, 0))
    assert isinstance(orders[helper.id], Move) and orders[helper.id].path[-1] == state.banks[0].vault.node


def test_no_rescue_when_the_teammate_cannot_arrive_in_time():
    state, victim, helper = under_attack(60)
    helper.edge, helper.node, helper.progress_m = None, state.banks[0].vault.node, 0.0   # far away at home
    brain = Convoy()
    brain.decide(view_of(state, 0))
    assert brain.rescue is None and brain.stats["rescues"] == 0


def test_no_rescue_for_little_cash():
    state, victim, helper = under_attack(60, cargo=50.0)
    brain = Convoy()
    brain.decide(view_of(state, 0))
    assert brain.rescue is None
