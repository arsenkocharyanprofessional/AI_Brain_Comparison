"""Step 3.7 check: the Planner and Greedy brains play full weeks."""

import pytest

import brains.planner as planner_module
from brains.greedy import RECENTLY_EMPTIED_TICKS, Greedy
from brains.planner import Planner
from engine import rules
from engine.actions import Collect
from engine.layout import ATMS_PER_BANK
from engine.game import play_tick
from engine.runner import brain_controller, play_game
from engine.state import create_state_from_file
from engine.vision import add_streets_of


class TripChecker:
    """Recorder that checks, after every tick, that no ATM is on two trips."""

    def __init__(self, brains):
        self.brains = brains
        self.ticks = 0

    def record(self, state):
        self.ticks += 1
        for brain in self.brains:
            on_trips = [atm for stops in brain.trips.values() for atm in stops]
            assert len(on_trips) == len(set(on_trips))


def money(state, bank_number=None):
    """Cash collected, delivered and lost at day end, from the event log."""
    totals = {"collect": 0.0, "deliver": 0.0, "day_end_loss": 0.0}
    prefix = f"B{bank_number}-" if bank_number is not None else ""
    for event in state.events:
        if event["type"] in totals and event["ultima"].startswith(prefix):
            totals[event["type"]] += event["amount"]
    return totals


@pytest.fixture(scope="module")
def planner_week():
    state = create_state_from_file(1)
    brains = [Planner() for _ in state.banks]
    checker = TripChecker(brains)
    play_game(state, brains, checker)
    return state, brains, checker


@pytest.fixture(scope="module")
def greedy_week():
    state = create_state_from_file(1)
    brains = [Greedy() for _ in state.banks]
    play_game(state, brains)
    return state, brains


# Planner

def test_five_planners_play_a_full_week(planner_week):
    state, brains, checker = planner_week
    assert checker.ticks == rules.DAYS_PER_WEEK * rules.TICKS_PER_DAY + 1   # plus the starting frame
    assert all(brain.csp_nodes > 0 for brain in brains)


def test_planner_money_adds_up_and_nothing_is_lost_at_day_end(planner_week):
    state, _, _ = planner_week
    for bank in state.banks:
        totals = money(state, bank.number)
        assert totals["collect"] > 0
        assert totals["day_end_loss"] == 0
        assert totals["collect"] == pytest.approx(totals["deliver"])
        prefix = f"B{bank.number}-"
        spent = sum(e["price"] for e in state.events if e["type"] == "buy" and e["ultima"].startswith(prefix))
        assert bank.vault.cash == pytest.approx(rules.STARTING_VAULT_CASH + totals["deliver"] - spent)


def test_every_planner_bank_finds_all_its_atms(planner_week):
    state, brains, _ = planner_week
    for bank, brain in zip(state.banks, brains):
        assert set(brain.learner.low) == {atm.node for atm in bank.atms}
        assert len(brain.learner.low) == ATMS_PER_BANK


def play_until(state, brains, wanted):
    controller = brain_controller(brains)
    while not wanted():
        play_tick(state, controller(state))


def test_a_dropped_trip_gives_its_atms_back(monkeypatch):
    state = create_state_from_file(1)
    brains = [Planner() for _ in state.banks]
    planner = brains[0]
    play_until(state, brains, lambda: any(len(stops) > 0 for stops in planner.trips.values()))
    ultima_id, stops = next((u, s) for u, s in planner.trips.items() if s)
    dropped = list(stops)
    views = []
    planner.decide = lambda view: views.append(view) or {}
    brain_controller(brains)(state)
    view = views[0]

    monkeypatch.setattr(planner_module, "MIN_TRIP_CASH", 0)
    free = list(view.ultimas)
    assert not set(dropped) & set(planner.candidate_atms(view, free))
    planner.drop_stops(ultima_id)
    assert planner.trips[ultima_id] == []          # it now drives home
    assert set(dropped) <= set(planner.candidate_atms(view, free))


def view_at_own_atm(tick):
    """Bank 0's first Ultima standing at one of its ATMs (whole map known), at this tick of Monday."""
    state = create_state_from_file(1)
    bank = state.banks[0]
    atm = bank.atms[0]
    bank.knowledge.seen_nodes = bank.knowledge.seen_nodes | set(state.graph.nodes)
    for node in state.graph.nodes:
        add_streets_of(state.graph, bank.knowledge.streets, node)
    bank.knowledge.atm_owner[atm.node] = 0
    bank.ultimas[0].node = atm.node
    atm.cash = 200.0
    state.tick = tick
    views = []

    class Catcher:
        def decide(self, view):
            views.append(view)
            return {}

    brain_controller([Catcher()] + [Catcher() for _ in range(4)])(state)
    return views[0], bank.ultimas[0].id, atm.node


@pytest.mark.parametrize("tick, collects", [(0, True), (rules.TICKS_PER_DAY - 5, False)])
def test_no_collecting_cash_that_cannot_reach_home_in_time(tick, collects):
    view, ultima_id, atm = view_at_own_atm(tick)
    planner = Planner()
    planner.learner.observe(view)
    planner.trips[ultima_id] = [atm]
    orders = planner.collect_orders(view)
    assert (orders.get(ultima_id) == Collect()) is collects
    assert planner.trips[ultima_id] == []          # last stop done or dropped: home next


# Greedy

def test_five_greedys_play_a_full_week_and_lose_nothing_at_day_end(greedy_week):
    state, _ = greedy_week
    for bank in state.banks:
        totals = money(state, bank.number)
        assert totals["collect"] > 0
        assert totals["day_end_loss"] == 0
        assert totals["collect"] == pytest.approx(totals["deliver"])


def test_greedy_does_not_return_to_an_atm_it_just_emptied(greedy_week):
    state, _ = greedy_week
    last_visit = {}
    for event in state.events:
        if event["type"] != "collect":
            continue
        when = (event["day"] - 1) * rules.TICKS_PER_DAY + event["tick"]
        if event["atm"] in last_visit:
            assert when - last_visit[event["atm"]] >= RECENTLY_EMPTIED_TICKS
        last_visit[event["atm"]] = when


def test_planner_collects_more_than_greedy_on_the_same_layout(planner_week, greedy_week):
    """A first look only; Gate A compares them on all 30 layouts."""
    planner_cash = money(planner_week[0])["deliver"]
    greedy_cash = money(greedy_week[0])["deliver"]
    assert planner_cash > greedy_cash
