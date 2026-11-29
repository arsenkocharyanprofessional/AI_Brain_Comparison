"""Step 5.6 check: the shared buy rule (buy early, stop near Friday)."""

from dataclasses import replace

from brains.driving import Driver
from brains.planner import UPGRADE_VALUES, Planner
from brains.shopping import Shopper
from engine.actions import Buy
from engine.runner import play_game
from engine.state import create_state_from_file
from tests.test_fighting import view_of, with_ultima


def shopper():
    return Shopper(Driver(), UPGRADE_VALUES)


def monday_view(day=1, tick=0):
    state = create_state_from_file(1)
    view = view_of(state, 0)
    return replace(view, day=day, tick=tick, ticks_left=600 - tick, vault_cash=5000)


def test_speed_is_worth_it_on_monday_but_nothing_on_thursday():
    ultima = monday_view().ultimas[0]
    assert shopper().best_upgrade(monday_view(), ultima, cash=5000, detour_ticks=0) == "speed"
    thursday = monday_view(day=4)
    assert shopper().best_upgrade(thursday, ultima, cash=5000, detour_ticks=0) is None


def test_the_detour_counts_against_the_gain():
    view = monday_view(day=2)
    ultima = view.ultimas[0]
    assert shopper().best_upgrade(view, ultima, cash=5000, detour_ticks=0) == "speed"
    assert shopper().best_upgrade(view, ultima, cash=5000, detour_ticks=200) is None


def test_two_ultimas_at_the_shop_never_break_the_reserve():
    view = monday_view()
    shop = 12345
    first, second = view.ultimas[0].id, view.ultimas[1].id
    view = with_ultima(with_ultima(view, first, node=shop), second, node=shop)
    view = replace(view, vault_cash=300 + 150)          # room for one tier 1 (100), not two
    rule = shopper()
    rule.going_to = {first: shop, second: shop}
    orders = rule.orders(view, free_ids=set())
    assert list(orders.values()).count(Buy("speed")) == 1


def test_planners_buy_early_in_the_week_and_stop():
    state = create_state_from_file(2)
    play_game(state, [Planner() for _ in range(5)])
    buy_days = [event["day"] for event in state.events if event["type"] == "buy"]
    assert buy_days, "no Planner bought anything"
    assert max(buy_days) <= 3
