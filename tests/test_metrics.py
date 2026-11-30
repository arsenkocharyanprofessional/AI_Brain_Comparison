"""Stage 8 metrics table: fights and cash per bank, on small hand made event logs."""

from experiments.metrics import find_fights, game_rows


def shot(tick, shooter, target, hit=False, day=1):
    return {"day": day, "tick": tick, "type": "shot", "shooter": shooter, "target": target, "hit": hit}


def death(tick, victim, killer, loot=0.0, lost=0.0, day=1):
    return {"day": day, "tick": tick, "type": "death", "victim": victim, "killer": killer, "loot": loot, "lost": lost}


def test_shots_closer_than_20_ticks_are_one_fight_and_a_gap_starts_a_new_one():
    fights = find_fights([shot(10, "B0-U0", "B1-U0"), shot(12, "B1-U0", "B0-U0"), shot(40, "B1-U0", "B0-U0")])
    assert len(fights) == 2
    assert fights[0]["starter"] == "B0-U0" and fights[1]["starter"] == "B1-U0"
    assert fights[0]["winner"] is None


def test_a_kill_wins_the_fight_and_the_next_shot_starts_a_new_one():
    events = [shot(10, "B0-U0", "B1-U0"), shot(10, "B1-U0", "B0-U0"), shot(12, "B0-U0", "B1-U0", hit=True),
              death(12, "B1-U0", "B0-U0"), shot(12, "B1-U0", "B0-U0"), shot(60, "B1-U0", "B0-U0")]
    fights = find_fights(events)
    assert [f["winner"] for f in fights] == ["B0-U0", None]


def test_a_death_by_a_third_bank_is_a_draw_for_the_pair():
    events = [shot(10, "B0-U0", "B1-U0"), shot(11, "B2-U0", "B1-U0", hit=True), death(11, "B1-U0", "B2-U0")]
    fights = find_fights(events)
    assert [f["winner"] for f in fights] == [None, "B2-U0"]


def test_bank_rows_count_cash_fights_and_rank():
    events = [
        {"day": 1, "tick": 5, "type": "collect", "ultima": "B0-U0", "atm": 1, "amount": 200.0},
        {"day": 1, "tick": 5, "type": "collect", "ultima": "B1-U0", "atm": 2, "amount": 100.0},
        shot(10, "B0-U0", "B1-U0", hit=True), death(10, "B1-U0", "B0-U0", loot=60.0, lost=40.0),
        {"day": 1, "tick": 20, "type": "deliver", "ultima": "B0-U0", "amount": 260.0},
        {"day": 1, "tick": 21, "type": "ammo_bought", "ultima": "B0-U0", "shots": 1, "cost": 1},
    ] + [{"day": day, "tick": 599, "type": "day_end", "vault_cash": [1259.0, 1000.0, 1000.0, 1000.0, 1000.0]}
         for day in range(1, 6)]
    game = {"layout": 1, "rotation": 0, "size_m": 2000, "brains": ["Hunter", "Planner", "Planner", "Planner", "Planner"],
            "vaults": [1259.0, 1000.0, 999.0, 1000.0, 1000.0], "events": events,
            "thinking": [{"own method nodes": 0, "shared base nodes": 0, "seconds": 0.0}] * 5}
    winner, loser = game_rows(game)[:2]
    assert winner["rank"] == 1 and loser["rank"] == 2
    assert winner["loot"] == 60.0 and loser["stolen_from_us"] == 60.0 and loser["destroyed"] == 40.0
    assert winner["collected"] + winner["loot"] == winner["delivered"]
    assert winner["vault"] == 1000 + winner["delivered"] - winner["ammo_spend"]
    assert (winner["fights"], winner["fights_started"], winner["fights_won"], winner["kills"]) == (1, 1, 1, 1)
    assert (loser["fights"], loser["fights_lost"], loser["deaths"]) == (1, 1, 1)
