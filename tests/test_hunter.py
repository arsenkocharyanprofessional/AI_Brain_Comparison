"""Hunter part 3 check: the Hunter brain (hunter plus three collectors)."""

from types import SimpleNamespace

import pytest

from brains.hunter import (FIGHT_DISTANCE_GUESS_M, GO_HOME_CARGO, PATROL_BAND_M, PATROL_DISTANCE_M, Hunter,
                           patrol_spots, ticks_to_catch)
from brains.interception import CARGO_GUESS, guessed_speed
from brains.planner import Planner
from engine import rules
from engine.actions import Move, Shoot
from engine.geometry import distance, node_xy
from engine.runner import play_game
from engine.state import create_state_from_file
from engine.vision import learn
from tests.test_fighting import view_of
from tests.test_line_of_fire import on_street, straight_streets

HUNTER = 3      # the last Ultima is the hunter
SCOUT = 2       # the one before it is the Planner's scout, a collector


def meeting(gap_m, our_number, their_cargo):
    """Our Ultima our_number and B1-U0 (carrying their_cargo) on a straight street, gap_m apart."""
    state = create_state_from_file(1)
    street = next(straight_streets(state, 80))
    ours = on_street(0, street, 10, number=our_number)
    theirs = on_street(1, street, 10 + gap_m)
    theirs.cargo = their_cargo
    state.banks[0].ultimas[our_number] = ours
    state.banks[1].ultimas[0] = theirs
    learn(state, state.banks[0].knowledge, list(state.graph.nodes))   # placed off its known map otherwise
    return state, ours, theirs


def order_for(state, ultima):
    return Hunter().decide(view_of(state, 0)).get(ultima.id)


def test_the_hunter_attacks_a_light_rival_worth_it():
    # Light rival 45 m away: gain 48 against cost 34, so the hunter shoots.
    state, ours, theirs = meeting(45, HUNTER, their_cargo=150)
    order = order_for(state, ours)
    assert isinstance(order, Shoot) and order.target == theirs.id


def test_a_collector_lets_the_same_chance_go():
    # Same light rival: not twice the cost, so a collector carries on.
    state, ours, theirs = meeting(45, 0, their_cargo=150)
    assert not isinstance(order_for(state, ours), Shoot)


def test_a_collector_takes_a_very_good_chance():
    # A wounded heavy rival 25 m away: two hits kill it, which the 2 shots of a drive past can do.
    state, ours, theirs = meeting(25, 0, their_cargo=450)
    theirs.hp = 2 * (rules.FIREPOWER - rules.ARMOR)          # 30 HP at 15 damage
    order = order_for(state, ours)
    assert isinstance(order, Shoot) and order.target == theirs.id


def test_a_collector_does_not_attack_a_healthy_rival_it_cannot_finish():
    # Full HP needs 7 hits; a collector that does not chase gets about 2 shots.
    state, ours, theirs = meeting(25, 0, their_cargo=450)
    assert not isinstance(order_for(state, ours), Shoot)
    state, hunter, theirs = meeting(25, HUNTER, their_cargo=450)
    assert isinstance(order_for(state, hunter), Shoot)        # the hunter, who chases, does


def test_nobody_attacks_an_empty_rival():
    for number in (0, HUNTER):
        state, ours, theirs = meeting(25, number, their_cargo=0)
        assert not isinstance(order_for(state, ours), Shoot)


def test_attack_decisions_are_logged_with_their_reason():
    state, ours, theirs = meeting(25, HUNTER, their_cargo=450)
    brain = Hunter()
    brain.decide(view_of(state, 0))
    entry = brain.decisions[-1]
    assert entry["ultima"] == ours.id and theirs.id in entry["text"]
    assert "expected gain" in entry["text"] and "expected cost" in entry["text"]


def test_a_heavy_hunter_takes_its_loot_home():
    state, ours, theirs = meeting(25, HUNTER, their_cargo=0)
    ours.cargo = GO_HOME_CARGO
    order = order_for(state, ours)
    assert isinstance(order, Move) and order.path[-1] == state.banks[0].vault.node


def test_catching_up_from_behind():
    hunter = SimpleNamespace(xy=(0.0, 0.0), cargo=0.0, cargo_capacity=rules.CARGO_CAPACITY,
                             top_speed=rules.SPEED_M_PER_TICK)
    heavy = SimpleNamespace(xy=(125.0, 0.0), cargo_label="heavy")
    # 125 m minus the fight distance (37.5 m) to close at 35 minus 27.1 m per tick.
    expected = (125 - FIGHT_DISTANCE_GUESS_M) / (rules.SPEED_M_PER_TICK - guessed_speed(heavy))
    assert ticks_to_catch(hunter, heavy) == pytest.approx(expected)
    assert ticks_to_catch(hunter, SimpleNamespace(xy=(20.0, 0.0), cargo_label="light")) == 0
    hunter.cargo = rules.CARGO_CAPACITY       # full: slower than a light rival
    assert ticks_to_catch(hunter, SimpleNamespace(xy=(125.0, 0.0), cargo_label="light")) is None
    assert CARGO_GUESS["light"] < rules.CARGO_CAPACITY


def test_patrol_spots_sit_near_each_rival_vault():
    state = create_state_from_file(11)
    learn(state, state.banks[0].knowledge, list(state.graph.nodes))
    view = view_of(state, 0)
    spots = patrol_spots(view)
    rival_vaults = [bank.vault.node for bank in state.banks[1:]]
    assert len(spots) == len(rival_vaults)
    for spot, vault in zip(spots, rival_vaults):
        gap = distance(node_xy(state.graph, spot), node_xy(state.graph, vault))
        assert abs(gap - PATROL_DISTANCE_M) <= PATROL_BAND_M


@pytest.mark.parametrize("layout_number", [1, 21])
def test_a_full_week_against_four_planners(layout_number):
    state = create_state_from_file(layout_number)
    hunter = Hunter()
    play_game(state, [hunter] + [Planner() for _ in range(4)])
    hunter_id = state.banks[0].ultimas[HUNTER].id
    assert hunter_id not in hunter.trips                  # the hunter never collects
    assert hunter.decisions                               # it found targets worth attacking
    attacks_by_hunter = [d for d in hunter.decisions if d["ultima"] == hunter_id]
    assert attacks_by_hunter
    assert hunter.hunt_nodes > 0
    collects_by_hunter = [e for e in state.events if e["type"] == "collect" and e["ultima"] == hunter_id]
    assert collects_by_hunter == []
    assert hunter.scout_id == state.banks[0].ultimas[SCOUT].id   # a collector scouts
    assert "exploring" not in hunter.hunter_time                  # the hunter only hunts
    assert hunter.hunter_time["waiting near a rival vault"] > 0


def test_one_fight_is_logged_once():
    state, ours, theirs = meeting(25, HUNTER, their_cargo=450)
    brain = Hunter()
    brain.decide(view_of(state, 0))
    brain.decide(view_of(state, 0))         # same fight, the next shot: no new entry
    attacks = [d for d in brain.decisions if d["how"] == "attacks"]
    assert len(attacks) == 1
    assert attacks[0]["target"] == theirs.id and 0 < attacks[0]["win_chance"] < 1


def test_the_bank_remembers_loaded_rivals_for_a_while():
    from brains.hunter import MEMORY_TICKS
    state, ours, theirs = meeting(25, 0, their_cargo=450)
    brain = Hunter()
    brain.decide(view_of(state, 0))
    assert theirs.id in brain.sightings
    state.banks[1].ultimas[0].respawn_left = 5          # out of sight (dead rivals are not seen)
    state.tick += MEMORY_TICKS
    brain.decide(view_of(state, 0))
    assert theirs.id in brain.sightings                 # still remembered after MEMORY_TICKS
    state.tick += 1
    brain.decide(view_of(state, 0))
    assert theirs.id not in brain.sightings             # then forgotten


def test_a_rival_seen_empty_is_forgotten():
    state, ours, theirs = meeting(25, 0, their_cargo=450)
    brain = Hunter()
    brain.decide(view_of(state, 0))
    theirs.cargo = 0
    brain.decide(view_of(state, 0))
    assert theirs.id not in brain.sightings
