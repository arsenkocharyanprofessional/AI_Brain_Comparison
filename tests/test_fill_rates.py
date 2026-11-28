"""Step 3.6 check: fill rate learning."""

from types import SimpleNamespace

import pytest

from brains.astar import astar
from brains.base import Brain
from brains.exploration import FrontierExplorer, heading_to
from brains.fill_rates import FillRateLearner, global_tick
from engine import rules
from engine.actions import Collect, Move
from engine.runner import play_game
from engine.state import create_state_from_file

ATM = 7


def look(learner, day, tick, cash=None):
    """Feed the learner one view; cash=None means nobody stands at the ATM."""
    view = SimpleNamespace(day=day, tick=tick, bank=0, atm_owners={ATM: 0},
                           atm_cash_here={} if cash is None else {ATM: cash})
    learner.observe(view)
    return view


def test_before_any_look_the_estimate_is_the_middle_of_the_range():
    learner = FillRateLearner()
    look(learner, 1, 0)
    assert learner.rate(ATM) == pytest.approx(0.8) and not learner.is_exact(ATM)


def test_one_look_below_the_cap_gives_the_exact_rate():
    learner = FillRateLearner()
    look(learner, 1, 200, cash=0.65 * 200)     # Monday starts at 0
    assert learner.is_exact(ATM) and learner.rate(ATM) == pytest.approx(0.65)


def test_a_full_atm_only_gives_a_lower_bound():
    learner = FillRateLearner()
    look(learner, 1, 500, cash=rules.ATM_CAP)  # full after 500 ticks: rate at least 0.6
    assert learner.low[ATM] == pytest.approx(0.6) and learner.high[ATM] == rules.FILL_RATE_MAX
    assert learner.rate(ATM) == pytest.approx(0.9)


def test_ticks_count_across_nights():
    learner = FillRateLearner()
    look(learner, 2, 100, cash=rules.ATM_CAP - 20)   # 700 ticks since Monday morning
    assert learner.rate(ATM) == pytest.approx(280 / 700)


def test_no_learning_across_a_collect():
    learner = FillRateLearner()
    view = look(learner, 1, 100, cash=50.0)          # rate 0.5
    learner.collected(view, ATM, cash_left=0.0)
    look(learner, 1, 101, cash=0.0)                  # emptied: must not read as a negative rate
    assert learner.rate(ATM) == pytest.approx(0.5)
    look(learner, 1, 141, cash=20.0)                 # 40 ticks later, 20 more
    assert learner.rate(ATM) == pytest.approx(0.5)


def test_expected_cash_grows_from_the_last_look_and_stops_at_the_cap():
    learner = FillRateLearner()
    look(learner, 1, 100, cash=50.0)
    assert learner.expected_cash(ATM, 300) == pytest.approx(150.0)
    assert learner.expected_cash(ATM, 2000) == rules.ATM_CAP


class CollectorBrain(Brain):
    """Explores until all 8 own ATMs are found (or Tuesday ends), then each
    Ultima loops over its share of them, collecting."""

    def __init__(self):
        self.learner = FillRateLearner()
        self.explorer = FrontierExplorer()
        self.visits = {}       # Ultima id -> how many ATMs it has visited
        self.routes = {}       # Ultima id -> (target, route)
        self.errors_by_day = {}

    def decide(self, view):
        self.learner.observe(view)
        own = sorted(node for node, owner in view.atm_owners.items() if owner == view.bank)
        orders, exploring = {}, set()
        if len(own) < len(view.ultimas) * 2 and view.day <= 2:
            return self.explorer.orders(view, {ultima.id for ultima in view.ultimas})
        for index, ultima in enumerate(view.ultimas):
            mine = own[index::len(view.ultimas)]
            if not mine:
                exploring.add(ultima.id)
                continue
            target = mine[self.visits.get(ultima.id, 0) % len(mine)]
            if ultima.edge is None and ultima.node == target:
                seen = view.atm_cash_here[target]
                taken = min(seen + self.learner.rate(target), rules.CARGO_CAPACITY - ultima.cargo)
                self.learner.collected(view, target, max(0.0, seen - taken))
                orders[ultima.id] = Collect()
                self.visits[ultima.id] = self.visits.get(ultima.id, 0) + 1
                continue
            known_target, route = self.routes.get(ultima.id, (None, ()))
            if known_target != target or heading_to(ultima) not in route:
                found = astar(view.known_map, heading_to(ultima), target).route
                if found is None:
                    exploring.add(ultima.id)   # seen, but no known road there yet
                    continue
                route = found.path
                self.routes[ultima.id] = (target, route)
            orders[ultima.id] = Move(route[route.index(heading_to(ultima)):])
        orders.update(self.explorer.orders(view, exploring))
        return orders


def learning_game(layout_number):
    state = create_state_from_file(layout_number)
    brains = [CollectorBrain() for _ in state.banks]
    errors = {day: [] for day in range(1, rules.DAYS_PER_WEEK + 1)}

    class Recorder:   # checks the estimates at the end of every day
        def record(self, state_now):
            if state_now.tick == 0 and state_now.day > 1:
                for bank, brain in zip(state_now.banks, brains):
                    for atm in bank.atms:
                        if atm.node in brain.learner.low:   # only ATMs the bank has found
                            errors[state_now.day - 1].append(abs(brain.learner.rate(atm.node) - atm.fill_rate))

    play_game(state, brains, Recorder())
    return state, brains, errors


def test_estimates_approach_the_true_rates_over_the_week():
    state, brains, errors = learning_game(1)
    mean_error = {day: sum(e) / len(e) for day, e in errors.items()}
    assert mean_error[1] > mean_error[5]
    assert mean_error[5] < 0.05
    for bank, brain in zip(state.banks, brains):
        for atm in bank.atms:
            if brain.learner.is_exact(atm.node):
                assert brain.learner.rate(atm.node) == pytest.approx(atm.fill_rate, abs=1e-6)
            else:
                assert brain.learner.low[atm.node] <= atm.fill_rate + 1e-9
