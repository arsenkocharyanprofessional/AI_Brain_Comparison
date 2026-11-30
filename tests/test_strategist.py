"""Strategist part 2 check: the Strategist brain."""

from types import SimpleNamespace

import pytest

from brains.astar import street_length
from brains.attacker import Attacker
from brains.hunter import Hunter
from brains.planner import Planner
from brains.danger import DANGER_RADIUS_M
from brains.strategist import CHASE_TICKS, ROUTE_DANGER_WEIGHT, Strategist
from brains.tactician import Tactician
from engine import rules
from engine.actions import Collect, Shoot
from engine.geometry import node_xy
from engine.runner import play_game
from engine.state import create_state_from_file
from tests.test_fighting import view_of
from tests.test_hunter import meeting

FIGHT_GAP_TICKS = 20


def first_order(state, ultima, brain=None):
    brain = brain or Strategist()
    return brain.decide(view_of(state, 0)).get(ultima.id), brain


def test_attacks_a_heavy_rival_and_logs_the_table():
    state, ours, theirs = meeting(25, 0, their_cargo=450)
    order, brain = first_order(state, ours)
    assert isinstance(order, Shoot) and order.target == theirs.id
    entry = brain.decisions[-1]
    assert entry["ultima"] == ours.id and entry["target"] == theirs.id
    assert entry["attack_value"] > entry["avoid_value"]
    assert "attack" in entry["text"] and "avoid" in entry["text"]
    assert brain.chases[ours.id] == (theirs.id, CHASE_TICKS - 1)


def test_leaves_an_empty_rival_alone():
    state, ours, theirs = meeting(25, 0, their_cargo=0)
    order, brain = first_order(state, ours)
    assert not isinstance(order, Shoot) and brain.decisions == []


def test_a_wounded_ultima_leaves_a_light_rival_alone():
    state, ours, theirs = meeting(25, 0, their_cargo=150)
    ours.hp = 70
    assert not isinstance(first_order(state, ours)[0], Shoot)


def test_late_in_the_day_cash_that_cannot_get_home_is_worth_nothing():
    state, ours, theirs = meeting(25, 0, their_cargo=450)
    ours.cargo = 200
    brain = Strategist()

    def stakes():
        view = view_of(state, 0)
        return brain.stakes(view, view.ultimas[0], view.enemies[0])

    loot, own_loss = stakes()
    assert loot == pytest.approx(rules.LOOT_SHARE * 450) and own_loss == pytest.approx(200 + rules.RESPAWN_TICKS)
    state.tick = rules.TICKS_PER_DAY - 15        # 15 ticks left: no way home after a 10 tick chase
    assert stakes() == (0.0, 15.0)               # only the 15 dead ticks are at stake


def test_the_chase_follows_the_rival_for_at_most_the_chase_ticks():
    state, ours, theirs = meeting(25, 0, their_cargo=450)
    brain = Strategist()
    view = view_of(state, 0)
    brain.decide(view)
    own = next(u for u in view.ultimas if u.id == ours.id)
    for _ in range(CHASE_TICKS - 1):
        assert brain.chased_rival(view, own).id == theirs.id
    assert brain.chased_rival(view, own) is None and ours.id not in brain.chases


def test_streets_near_a_dangerous_sighting_cost_more():
    state = create_state_from_file(1)
    graph = state.graph
    start, end = next(iter(graph.edges()))
    brain = Strategist()
    length = street_length(graph, start, end)
    assert brain.danger.street_cost(graph, start, end) == pytest.approx(length)
    brain.beliefs.counts[2] = {"attacked": 3, "peaceful": 1, "their_kills": 0, "our_kills": 0}
    brain.danger.spots["B2-U0"] = (node_xy(graph, end), 0, 2)
    view = SimpleNamespace(day=1, tick=0, enemies=())
    brain.danger.remember(view)
    danger = brain.bank_danger(2)               # aggression 4 / 6, strength 50 percent
    assert danger == pytest.approx(4 / 6)
    assert brain.danger.street_cost(graph, start, end) == pytest.approx(length * (1 + ROUTE_DANGER_WEIGHT * danger))
    far = (node_xy(graph, end)[0] + DANGER_RADIUS_M + 1, node_xy(graph, end)[1])
    brain.danger.spots["B2-U0"] = (far, 0, 2)
    brain.danger.remember(view)
    assert brain.danger.street_cost(graph, start, end) == pytest.approx(length)


def test_armor_is_worth_more_the_more_the_bank_is_attacked():
    brain = Strategist()
    view = SimpleNamespace(day=2, tick=0)
    brain.update_armor_value(view)
    assert brain.shopper.value_per_tick["armor"][0] == 0
    brain.beliefs.counts[1] = {"attacked": 12}
    brain.update_armor_value(view)
    quiet = brain.shopper.value_per_tick["armor"][0]
    brain.beliefs.counts[1] = {"attacked": 24}
    brain.update_armor_value(view)
    assert quiet > 0 and brain.shopper.value_per_tick["armor"][0] == pytest.approx(2 * quiet)
    assert "armor" not in Planner().shopper.value_per_tick     # the Planner's table is not changed


def fights_we_started(events, prefix):
    """(ultima, rival, week tick) of every shot of ours at a rival with no shot between them in 20 ticks."""
    last_shot = {}
    started = []
    for event in events:
        if event["type"] != "shot":
            continue
        tick = (event["day"] - 1) * rules.TICKS_PER_DAY + event["tick"]
        pair = frozenset((event["shooter"], event["target"]))
        quiet = tick - last_shot.get(pair, -1000) > FIGHT_GAP_TICKS
        if quiet and event["shooter"].startswith(prefix):
            started.append((event["shooter"], event["target"], tick))
        last_shot[pair] = tick
    return started


def test_a_full_week_starts_fights_only_by_its_table():
    state = create_state_from_file(1)
    strategist = Strategist()
    play_game(state, [strategist, Hunter(), Planner(), Tactician(), Attacker()])
    started = fights_we_started(state.events, "B0-")
    decided = {(d["ultima"], d["target"], (d["day"] - 1) * rules.TICKS_PER_DAY + d["tick"])
               for d in strategist.decisions}
    assert started and set(started) <= decided
    assert all("(empty)" not in d["text"] for d in strategist.decisions)
    assert 0 < strategist.chase_ticks <= CHASE_TICKS * len(strategist.decisions)
    assert strategist.strategy_nodes > 0
    assert strategist.beliefs.aggression(4) > strategist.beliefs.aggression(2)   # the attacker vs a Planner
