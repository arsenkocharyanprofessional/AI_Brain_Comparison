"""Strategist part 1 check: what it believes about each rival bank."""

import random
from types import SimpleNamespace

import pytest

from brains.attacker import Attacker
from brains.beliefs import MEETING_GAP_TICKS, RivalBeliefs, bank_of, beta_mean
from brains.hunter import Hunter
from brains.planner import Planner
from engine.actions import Shoot
from engine.runner import play_game
from engine.state import create_state_from_file

OURS, THEIRS = "B0-U0", "B2-U1"


def own(targets=(), shot_by=(), dead=False, name=OURS):
    return SimpleNamespace(id=name, targets=tuple(targets), shot_by=tuple(shot_by),
                           respawn_left=40 if dead else 0, xy=(0.0, 0.0), top_speed=35.0)


def rival(name=THEIRS):
    return SimpleNamespace(id=name, bank=bank_of(name), xy=(30.0, 0.0))


def look(beliefs, tick, ultimas, enemies=(), our_shots=None):
    view = SimpleNamespace(day=1, tick=tick, ultimas=tuple(ultimas), enemies=tuple(enemies))
    beliefs.observe(view, our_shots or {})


def test_estimates_start_even_and_follow_the_counts():
    assert beta_mean(0, 0) == 0.5
    assert beta_mean(4, 2) == pytest.approx(5 / 8)       # attacked in 4 of 6 meetings
    assert beta_mean(0, 6) == pytest.approx(1 / 8)       # never attacked in 6
    assert RivalBeliefs().aggression(3) == 0.5 and RivalBeliefs().strength(3) == 0.5


def test_a_rival_that_shoots_first_attacked_us():
    beliefs = RivalBeliefs()
    look(beliefs, 0, [own(targets=[THEIRS])], [rival()])
    look(beliefs, 1, [own(targets=[THEIRS], shot_by=[THEIRS])], [rival()])
    look(beliefs, 2, [own(targets=[THEIRS], shot_by=[THEIRS])], [rival()])   # same meeting
    assert beliefs.counts[2]["attacked"] == 1
    assert beliefs.aggression(2) == pytest.approx(2 / 3)


def test_shooting_back_after_our_first_shot_says_nothing():
    beliefs = RivalBeliefs()
    look(beliefs, 0, [own(targets=[THEIRS])], [rival()])
    look(beliefs, 1, [own(targets=[THEIRS])], [rival()], our_shots={OURS: THEIRS})
    look(beliefs, 2, [own(targets=[THEIRS], shot_by=[THEIRS])], [rival()])
    for tick in range(3, 3 + MEETING_GAP_TICKS + 2):
        look(beliefs, tick, [own()], [])
    assert beliefs.aggression(2) == 0.5


def test_shots_in_the_same_tick_count_as_an_attack():
    beliefs = RivalBeliefs()
    look(beliefs, 1, [own(targets=[THEIRS], shot_by=[THEIRS])], [rival()], our_shots={OURS: THEIRS})
    assert beliefs.counts[2]["attacked"] == 1


def test_a_meeting_without_shots_is_peaceful_once_over():
    beliefs = RivalBeliefs()
    look(beliefs, 0, [own(targets=[THEIRS])], [rival()])
    look(beliefs, MEETING_GAP_TICKS, [own()], [])
    assert 2 not in beliefs.counts                       # not over yet
    look(beliefs, MEETING_GAP_TICKS + 1, [own()], [])
    assert beliefs.counts[2]["peaceful"] == 1 and beliefs.aggression(2) == pytest.approx(1 / 3)


def test_deaths_on_both_sides():
    beliefs = RivalBeliefs()
    look(beliefs, 0, [own(), own(name="B0-U1")], [rival(), rival("B3-U0")])
    # Our U0 is killed by bank 2; our U1 shot B3-U0, which is gone from view now.
    look(beliefs, 1, [own(dead=True, shot_by=[THEIRS]), own(name="B0-U1")], [rival()],
         our_shots={"B0-U1": "B3-U0"})
    assert beliefs.counts[2]["their_kills"] == 1 and beliefs.strength(2) == pytest.approx(2 / 3)
    assert beliefs.counts[3]["our_kills"] == 1 and beliefs.strength(3) == pytest.approx(1 / 3)


def test_a_rival_we_did_not_shoot_that_leaves_is_not_a_kill():
    beliefs = RivalBeliefs()
    look(beliefs, 0, [own()], [rival()])
    look(beliefs, 1, [own()], [])
    assert beliefs.strength(2) == 0.5


def test_learns_a_made_up_attack_rate():
    rng = random.Random(3)
    beliefs = RivalBeliefs()
    tick = 0
    for _ in range(300):
        attacks = rng.random() < 0.3
        look(beliefs, tick, [own(targets=[THEIRS])], [rival()])
        look(beliefs, tick + 1, [own(targets=[THEIRS], shot_by=[THEIRS] if attacks else [])], [rival()])
        tick += MEETING_GAP_TICKS + 5
        look(beliefs, tick, [own()], [])
    assert beliefs.counts[2]["attacked"] + beliefs.counts[2]["peaceful"] == 300
    assert beliefs.aggression(2) == pytest.approx(0.3, abs=0.08)   # standard error about 0.026


class Watcher(Planner):
    """A Planner that keeps the Strategist's notes, to check them against the game's own events."""

    def __init__(self):
        super().__init__()
        self.beliefs = RivalBeliefs()
        self.last_shots = {}

    def decide(self, view):
        self.beliefs.observe(view, self.last_shots)
        orders = super().decide(view)
        self.last_shots = {u: o.target for u, o in orders.items() if isinstance(o, Shoot)}
        return orders


def test_deaths_match_the_game_in_a_full_week():
    state = create_state_from_file(1)
    watcher = Watcher()
    play_game(state, [watcher, Attacker(), Hunter(), Planner(), Planner()])
    deaths = [e for e in state.events if e["type"] == "death"]
    for bank in (1, 2):
        their_kills = sum(1 for e in deaths if e["victim"].startswith("B0-") and e["killer"].startswith(f"B{bank}-"))
        our_kills = sum(1 for e in deaths if e["killer"] and e["killer"].startswith("B0-")
                        and e["victim"].startswith(f"B{bank}-"))
        counts = watcher.beliefs.counts.get(bank, {})
        assert counts.get("their_kills", 0) == their_kills
        assert counts.get("our_kills", 0) == our_kills
    assert watcher.beliefs.aggression(1) > watcher.beliefs.aggression(3)    # the attacker against a Planner
