"""Convoy part 1 check: handing over cash between teammates (engine)."""

import pytest

from engine import rules
from engine.actions import Handover, Move, Shoot
from engine.cash import hand_over
from engine.game import play_tick
from engine.runner import check_orders
from engine.state import create_state_from_file
from tests.test_line_of_fire import on_street, straight_streets


def teammates(gap_m, giver_cargo=400.0, receiver_cargo=0.0):
    """B0-U0 (the giver) and B0-U1 on one straight street, gap_m apart."""
    state = create_state_from_file(1)
    street = next(straight_streets(state, 80))
    giver, receiver = on_street(0, street, 10, number=0), on_street(0, street, 10 + gap_m, number=1)
    giver.cargo, receiver.cargo = giver_cargo, receiver_cargo
    state.banks[0].ultimas[0], state.banks[0].ultimas[1] = giver, receiver
    return state, giver, receiver, street


def handovers(state):
    return [e for e in state.events if e["type"] == "handover"]


def test_a_teammate_within_range_gets_all_the_cash():
    state, giver, receiver, _ = teammates(25)
    play_tick(state, {giver.id: Handover(receiver.id)})
    assert (giver.cargo, receiver.cargo) == (0.0, 400.0)
    assert handovers(state) == [{"day": 1, "tick": 0, "type": "handover", "ultima": giver.id,
                                 "receiver": receiver.id, "amount": 400.0}]


def test_only_what_fits_is_handed_over():
    state, giver, receiver, _ = teammates(25, giver_cargo=400.0, receiver_cargo=rules.CARGO_CAPACITY - 150)
    play_tick(state, {giver.id: Handover(receiver.id)})
    assert (giver.cargo, receiver.cargo) == (250.0, rules.CARGO_CAPACITY)


def test_too_far_is_a_bug():
    state, giver, receiver, _ = teammates(rules.HANDOVER_RANGE_M + 5)
    with pytest.raises(ValueError, match="too far"):
        play_tick(state, {giver.id: Handover(receiver.id)})


def test_the_receiver_can_drive_away_in_the_same_tick():
    # Range is checked from the start of the tick, and the receiver's own action still happens.
    state, giver, receiver, street = teammates(25)
    play_tick(state, {giver.id: Handover(receiver.id), receiver.id: Move((street[1],))})
    assert receiver.cargo == 400.0 and receiver.progress_m > 35


def test_only_a_teammate_can_receive():
    state, giver, _, _ = teammates(25)
    with pytest.raises(ValueError, match="not its teammate"):
        check_orders(state.banks[0], {giver.id: Handover("B1-U0")})
    rival = state.banks[1].ultimas[0]
    positions = {giver.id: (0.0, 0.0), rival.id: (10.0, 0.0)}
    for receiver in (rival, giver):
        with pytest.raises(ValueError, match="only hand over to a teammate"):
            hand_over(giver, receiver, positions)


def test_cash_cannot_be_passed_on_in_the_tick_it_arrives():
    state, giver, receiver, _ = teammates(25, receiver_cargo=100.0)
    with pytest.raises(ValueError, match="both give and receive"):
        play_tick(state, {giver.id: Handover(receiver.id), receiver.id: Handover(giver.id)})


def shot_in_the_handover_tick(victim_is_giver):
    """Games where a rival kills the giver or the receiver in the tick of the handover."""
    outcomes = []
    for seed in range(30):
        state, giver, receiver, street = teammates(25)
        state.shot_seed = seed
        victim = giver if victim_is_giver else receiver
        victim.hp = rules.FIREPOWER - rules.ARMOR      # one hit kills
        rival = on_street(1, street, victim.progress_m + 5)
        state.banks[1].ultimas[0] = rival
        play_tick(state, {giver.id: Handover(receiver.id), rival.id: Shoot(victim.id)})
        outcomes.append((victim.is_dead, giver, receiver, state))
    return outcomes


def test_a_giver_killed_by_a_shot_hands_over_nothing():
    outcomes = shot_in_the_handover_tick(victim_is_giver=True)
    killed = [o for o in outcomes if o[0]]
    assert killed and len(killed) < len(outcomes)     # the 90 percent shot both hit and missed
    for dead, giver, receiver, state in outcomes:
        assert receiver.cargo == (0.0 if dead else 400.0)


def test_a_receiver_killed_by_a_shot_takes_nothing():
    outcomes = shot_in_the_handover_tick(victim_is_giver=False)
    assert any(o[0] for o in outcomes)
    for dead, giver, receiver, state in outcomes:
        assert giver.cargo == (400.0 if dead else 0.0)
        assert bool(handovers(state)) != dead          # nothing handed over, nothing logged
