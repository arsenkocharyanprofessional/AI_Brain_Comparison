"""Step 3.3 check: frontier exploration split among teammates."""

import itertools

import pytest

from brains.base import Brain
from brains.exploration import TARGET_SPACING_SHARE, FrontierExplorer
from engine import rules
from engine.game import play_tick
from engine.geometry import distance, node_xy
from engine.runner import brain_controller
from engine.state import create_state_from_file
from engine.vision import known_share


class ExplorerBrain(Brain):
    """Sends all its Ultimas exploring. Used only in tests."""

    def __init__(self):
        self.explorer = FrontierExplorer()
        self.views = []

    def decide(self, view):
        self.views = [view]   # the latest view, for checks
        return self.explorer.orders(view, {ultima.id for ultima in view.ultimas})


def play(state, brains, ticks):
    controller = brain_controller(brains)
    for _ in range(ticks):
        play_tick(state, controller(state))


def explore(layout_number, ticks):
    state = create_state_from_file(layout_number)
    brains = [ExplorerBrain() for _ in state.banks]
    play(state, brains, ticks)
    return state, brains


def test_targets_are_unseen_spots_on_the_known_map():
    state, brains = explore(1, 30)
    for bank, brain in zip(state.banks, brains):
        view = brain.views[0]
        for target in brain.explorer.targets.values():
            assert target in view.known_map and target not in view.known_nodes


def test_teammates_spread_out_to_different_targets():
    state, brains = explore(1, 150)
    spacing = TARGET_SPACING_SHARE * rules.VISION_M
    for bank, brain in zip(state.banks, brains):
        targets = list(brain.explorer.targets.values())
        assert len(set(targets)) == len(targets) == rules.ULTIMAS_PER_BANK
        for a, b in itertools.combinations(targets, 2):
            assert distance(node_xy(state.graph, a), node_xy(state.graph, b)) >= spacing


def test_known_map_grows_every_day_until_all_is_known():
    state = create_state_from_file(11)
    brains = [ExplorerBrain() for _ in state.banks]
    shares = []
    for _ in range(3):
        play(state, brains, rules.TICKS_PER_DAY)
        shares.append([known_share(state, bank) for bank in state.banks])
    for day_before, day_after in zip(shares, shares[1:]):
        assert all(after > before or before == 1.0 for before, after in zip(day_before, day_after))


@pytest.mark.parametrize("layout_number, at_least", [(1, 0.99), (11, 0.95), (21, 0.80)])
def test_most_of_the_map_is_known_by_day_3(layout_number, at_least):
    state, _ = explore(layout_number, 3 * rules.TICKS_PER_DAY)
    assert all(known_share(state, bank) >= at_least for bank in state.banks)


def test_when_everything_is_explored_ultimas_wait_and_stop_searching():
    state, brains = explore(1, 3 * rules.TICKS_PER_DAY)
    assert all(known_share(state, bank) == 1.0 for bank in state.banks)
    nodes_before = [brain.explorer.search_nodes for brain in brains]
    play(state, brains, 50)
    assert [brain.explorer.search_nodes for brain in brains] == nodes_before
    for brain in brains:
        view = brain.views[0]
        assert brain.explorer.orders(view, {ultima.id for ultima in view.ultimas}) == {}


def test_exploration_is_deterministic():
    first, _ = explore(21, 300)
    second, _ = explore(21, 300)
    assert [b.knowledge.seen_nodes for b in first.banks] == [b.knowledge.seen_nodes for b in second.banks]
