"""Stage 8 statistics: the hand made parts checked on small examples."""

import pytest
from scipy import stats

from experiments.results_stats import confidence_interval, holm, layout_averages, who_robs_whom


def test_holm_by_hand():
    # sorted 0.01, 0.02, 0.04 times 3, 2, 1 -> 0.03, 0.04, 0.04 (never decreasing)
    assert holm([0.04, 0.01, 0.02]) == pytest.approx([0.04, 0.03, 0.04])
    assert holm([0.5, 0.6]) == [1.0, 1.0]


def test_confidence_interval_matches_scipy():
    values = [3.0, 5.0, 4.0, 8.0, 6.0]
    mean = sum(values) / len(values)
    expected = stats.t.interval(0.95, len(values) - 1, loc=mean, scale=stats.sem(values))
    assert confidence_interval(values) == pytest.approx(expected)


def test_layout_averages_average_the_rotations():
    rows = [{"brain": "Hunter", "layout": 1, "vault": 100.0}, {"brain": "Hunter", "layout": 1, "vault": 300.0},
            {"brain": "Hunter", "layout": 2, "vault": 50.0}]
    assert layout_averages(rows, "vault") == {"Hunter": {1: 200.0, 2: 50.0}}


def test_who_robs_whom_counts_loot_per_game():
    game = {"brains": ["Hunter", "Planner", "Tactician", "Strategist", "Convoy"],
            "events": [{"type": "death", "killer": "B0-U3", "victim": "B1-U0", "loot": 120.0},
                       {"type": "death", "killer": None, "victim": "B2-U0", "loot": 0.0}]}
    empty = {"brains": game["brains"], "events": []}
    loot = who_robs_whom([game, empty])
    assert loot["Hunter"]["Planner"] == 60.0
    assert sum(sum(row.values()) for row in loot.values()) == 60.0
