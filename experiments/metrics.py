"""Stage 8 step 2: the metrics of the 150 games in one table.

Reads the games saved by experiments/batch.py and writes one row per bank
per game (150 games x 5 banks = 750 rows) to experiments/output/metrics.csv.

Columns:
  game        layout, rotation, map_km, seat, brain
  result      vault (final vault cash), rank (1 = most cash in the game)
  cash by day vault_day1 ... vault_day5 (vault cash at each day end)
  cash flow   collected (taken from own ATMs), delivered (brought into the vault),
              loot (taken from rival Ultimas it killed), stolen_from_us (rivals' loot
              from our dead Ultimas), destroyed (the rest of our dead Ultimas' cargo),
              day_end_loss (cash still carried at a day end), shop_spend, ammo_spend
  fights      fights, fights_started, fights_won, fights_lost, fights_draw,
              shots, hits, kills, deaths
  thinking    own_method_nodes, shared_base_nodes, think_seconds

Fight (CLAUDE.md, fight definition): one pair of Ultimas from different
banks; it starts at the first shot between them and ends at a death or
after 20 ticks with no shots between them. A death of one of the two, by
the other, inside the fight: the killer wins. Every other fight is a draw.
CLAUDE.md also says that otherwise whoever left line of fire first loses,
but the event log does not record line of fire, so those fights are draws.

Run from the repository folder:  python -m experiments.metrics
"""

import csv
from pathlib import Path

from engine import rules
from experiments.batch import all_jobs, load_game

FIGHT_GAP_TICKS = 20
OUTPUT = Path(__file__).resolve().parent / "output" / "metrics.csv"
DAYS = range(1, rules.DAYS_PER_WEEK + 1)


def week_tick(event) -> int:
    return (event["day"] - 1) * rules.TICKS_PER_DAY + event["tick"]


def bank_of(ultima_id: str) -> int:
    return int(ultima_id[1:ultima_id.index("-")])      # "B3-U1" -> 3


def find_fights(events) -> list[dict]:
    """Every fight with who started it and who won (None for a draw), oldest first."""
    deaths = [e for e in events if e["type"] == "death"]
    open_fights = {}              # pair of Ultima ids -> fight
    fights = []
    for event in events:
        if event["type"] != "shot":
            continue
        tick = week_tick(event)
        pair = frozenset((event["shooter"], event["target"]))
        fight = open_fights.get(pair)
        ended_before = fight is not None and fight["ended"] and tick > fight["last_shot"]   # shots of one tick are one fight
        if fight is None or ended_before or tick - fight["last_shot"] > FIGHT_GAP_TICKS:
            fight = {"pair": pair, "starter": event["shooter"], "first_shot": tick, "last_shot": tick,
                     "winner": None, "ended": False}
            open_fights[pair] = fight
            fights.append(fight)
        fight["last_shot"] = tick
        for death in deaths:
            if death["victim"] in pair and week_tick(death) == tick and death["killer"] in pair:
                fight["winner"] = death["killer"]
                fight["ended"] = True
    return fights


def bank_row(game: dict, seat: int, fights: list[dict]) -> dict:
    prefix = f"B{seat}-"
    events = game["events"]

    def ours(ultima_id) -> bool:
        return ultima_id is not None and ultima_id.startswith(prefix)

    deaths = [e for e in events if e["type"] == "death"]
    shots = [e for e in events if e["type"] == "shot" and ours(e["shooter"])]
    our_fights = [f for f in fights if any(ours(u) for u in f["pair"])]
    day_ends = [e["vault_cash"][seat] for e in events if e["type"] == "day_end"]
    thinking = game["thinking"][seat]
    row = {
        "layout": game["layout"], "rotation": game["rotation"], "map_km": game["size_m"] / 1000,
        "seat": seat, "brain": game["brains"][seat],
        "vault": game["vaults"][seat],
        "rank": 1 + sum(1 for other in game["vaults"] if other > game["vaults"][seat]),
    }
    for day, cash in zip(DAYS, day_ends):
        row[f"vault_day{day}"] = cash
    row.update({
        "collected": sum(e["amount"] for e in events if e["type"] == "collect" and ours(e["ultima"])),
        "delivered": sum(e["amount"] for e in events if e["type"] == "deliver" and ours(e["ultima"])),
        "loot": sum(e["loot"] for e in deaths if ours(e["killer"])),
        "stolen_from_us": sum(e["loot"] for e in deaths if ours(e["victim"])),
        "destroyed": sum(e["lost"] for e in deaths if ours(e["victim"])),
        "day_end_loss": sum(e["amount"] for e in events if e["type"] == "day_end_loss" and ours(e["ultima"])),
        "shop_spend": sum(e["price"] for e in events if e["type"] == "buy" and ours(e["ultima"])),
        "ammo_spend": sum(e["cost"] for e in events if e["type"] == "ammo_bought" and ours(e["ultima"])),
        "fights": len(our_fights),
        "fights_started": sum(1 for f in our_fights if ours(f["starter"])),
        "fights_won": sum(1 for f in our_fights if ours(f["winner"])),
        "fights_lost": sum(1 for f in our_fights if f["winner"] is not None and not ours(f["winner"])),
        "fights_draw": sum(1 for f in our_fights if f["winner"] is None),
        "shots": len(shots),
        "hits": sum(1 for e in shots if e["hit"]),
        "kills": sum(1 for e in deaths if ours(e["killer"])),
        "deaths": sum(1 for e in deaths if ours(e["victim"])),
        "own_method_nodes": thinking["own method nodes"],
        "shared_base_nodes": thinking["shared base nodes"],
        "think_seconds": thinking["seconds"],
    })
    return row


def game_rows(game: dict) -> list[dict]:
    fights = find_fights(game["events"])
    return [bank_row(game, seat, fights) for seat in range(rules.NUM_BANKS)]


def all_rows(output_dir=None) -> list[dict]:
    rows = []
    for layout, rotation in all_jobs():
        game = load_game(layout, rotation) if output_dir is None else load_game(layout, rotation, output_dir)
        rows.extend(game_rows(game))
    return rows


def main() -> None:
    rows = all_rows()
    OUTPUT.parent.mkdir(exist_ok=True)
    with OUTPUT.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} rows written to {OUTPUT}")


if __name__ == "__main__":
    main()
