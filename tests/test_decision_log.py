"""Step 6.5 part 1 check: every brain writes its decisions with a reason, and the replay keeps them."""

from types import SimpleNamespace

import pytest

from app.make_replay import make_replay
from brains.decision_log import DecisionLog, merged
from engine.replay import load_replay

BRAIN_NAMES = ["Planner", "Hunter", "Tactician", "Strategist", "Convoy"]
EVERYDAY = {"plans a trip", "drives home", "explores", "scouts"}       # every bank, every week
OWN_DECISIONS = {"Hunter": {"attacks", "intercepts", "chases"}, "Tactician": {"fights"},
                 "Strategist": {"attacks"}, "Convoy": {"meets the courier", "hands over"}}


def at(day, tick):
    return SimpleNamespace(day=day, tick=tick)


def test_a_lasting_state_is_written_once():
    log = DecisionLog()
    for tick in range(3):
        log.record(at(1, tick), "B0-U0", "explores", "unknown streets remain")
        log.end_tick()
    log.record(at(1, 3), "B0-U0", "plans a trip", "1 ATM", about=(5,))
    log.end_tick()
    log.record(at(1, 4), "B0-U0", "plans a trip", "1 ATM", about=(6,))   # another trip is new
    log.end_tick()
    assert [(e["tick"], e["how"]) for e in log.entries] == [(0, "explores"), (3, "plans a trip"), (4, "plans a trip")]
    assert log.entries[0]["text"] == "B0-U0 explores: unknown streets remain"


def test_the_last_record_of_a_tick_counts():
    # The Convoy changes the Planner's order for its courier later in the same tick.
    log = DecisionLog()
    for tick in range(2):
        log.record(at(1, tick), "B0-U3", "waits at the vault", "nothing to do")
        log.record(at(1, tick), "B0-U3", "waits among its ATMs", "the courier")
        log.end_tick()
    assert [e["how"] for e in log.entries] == ["waits among its ATMs"]


def test_after_a_death_or_a_new_day_the_same_state_is_new_again():
    log = DecisionLog()
    log.record(at(1, 0), "B0-U0", "explores", "x")
    log.end_tick()
    log.forget("B0-U0")
    log.record(at(1, 50), "B0-U0", "explores", "x")
    log.end_tick()
    log.new_day()
    log.record(at(2, 0), "B0-U0", "explores", "x")
    log.end_tick()
    assert [(e["day"], e["tick"]) for e in log.entries] == [(1, 0), (1, 50), (2, 0)]


def test_merged_keeps_time_order():
    first = [{"day": 1, "tick": 5, "text": "a"}, {"day": 2, "tick": 0, "text": "b"}]
    second = [{"day": 1, "tick": 9, "text": "c"}]
    assert [e["text"] for e in merged(first, second)] == ["a", "c", "b"]


@pytest.fixture(scope="module")
def decisions(tmp_path_factory):
    path = make_replay(1, BRAIN_NAMES, tmp_path_factory.mktemp("replays"))
    return load_replay(path)["decisions"]


def test_every_brain_explains_its_everyday_and_its_own_decisions(decisions):
    for bank, name in enumerate(BRAIN_NAMES):
        hows = {d["how"] for d in decisions if d["ultima"].startswith(f"B{bank}-")}
        assert EVERYDAY <= hows, name
        assert hows & OWN_DECISIONS.get(name, hows), name


def test_shopping_and_fleeing_are_explained(decisions):
    hows = {d["how"] for d in decisions}
    assert {"drives to a shop", "flees home", "shoots back", "repairs at the vault"} <= hows


def test_decisions_are_readable_and_in_time_order(decisions):
    assert 300 < len(decisions) < 3000          # a few hundred a week for 5 banks, not one per tick
    assert decisions == sorted(decisions, key=lambda d: (d["day"], d["tick"]))
    for decision in decisions:
        assert set(decision) == {"day", "tick", "ultima", "how", "text"}
        assert decision["text"].startswith(f"{decision['ultima']} ")
        assert len(decision["text"]) > len(decision["ultima"]) + len(decision["how"]) + 5   # a reason too
