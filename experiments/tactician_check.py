"""Tactician part 3: how the Tactician does when it is attacked (45 weeks).

Planners never attack, so the Tactician is tested against the Hunter. Weeks:
layouts 1 to 3, 11 to 13 and 21 to 23, the studied bank in each of the 5
seats, the Hunter in the next seat, Planners in the other three. The same
weeks with a Planner as the studied bank give the comparison seat by seat.

Variants of the studied bank:
  planner      a Planner (the comparison)
  normal       the Tactician as built
  free_armor   the Tactician, every Ultima with armor tier 1 from Monday
  free_fp      the Tactician, every Ultima with firepower tier 1 from Monday

Run from the repository folder:  python -m experiments.tactician_check
Results go to experiments/output/tactician_check.json and a summary is printed.
"""

import json
import statistics
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

from brains.hunter import Hunter
from brains.planner import Planner
from brains.tactician import Tactician
from engine import rules
from engine.runner import play_game
from engine.state import create_state_from_file

LAYOUTS = (1, 2, 3, 11, 12, 13, 21, 22, 23)
MAP_SIZE = {1: "2 km", 2: "2 km", 3: "2 km", 11: "2.5 km", 12: "2.5 km", 13: "2.5 km",
            21: "3 km", 22: "3 km", 23: "3 km"}
VARIANTS = ("planner", "normal", "free_armor", "free_fp")
FREE_UPGRADE = {"free_armor": "armor", "free_fp": "firepower"}
OUTPUT = Path(__file__).resolve().parent / "output" / "tactician_check.json"
FIGHT_GAP_TICKS = 20          # the fight definition in CLAUDE.md


def week_tick(event) -> int:
    return (event["day"] - 1) * rules.TICKS_PER_DAY + event["tick"]


def make_brain(variant, state, seat):
    if variant == "planner":
        return Planner()
    for ultima in state.banks[seat].ultimas:
        if variant in FREE_UPGRADE:
            ultima.upgrades[FREE_UPGRADE[variant]] = 1
    return Tactician()


def attacks_on(events, prefix) -> list:
    """Every fight a rival started against one of our Ultimas, and how it ended.

    A fight is one (rival, own Ultima) pair; it starts at the rival's first
    shot and ends at a death or after FIGHT_GAP_TICKS without shots between them.
    """
    open_fights = {}              # (rival, ours) -> {"last": tick, "outcome": ...}
    finished = []
    for event in events:
        tick = week_tick(event)
        for pair, fight in list(open_fights.items()):
            if tick > fight["last"] + FIGHT_GAP_TICKS:
                finished.append(open_fights.pop(pair))
        if event["type"] == "shot":
            shooter, target = event["shooter"], event["target"]
            if target.startswith(prefix) and not shooter.startswith(prefix):
                open_fights.setdefault((shooter, target), {"last": tick, "outcome": "both lived"})["last"] = tick
            elif shooter.startswith(prefix) and (target, shooter) in open_fights:
                open_fights[(target, shooter)]["last"] = tick
        if event["type"] == "death":
            for (rival, ours), fight in list(open_fights.items()):
                if event["victim"] == ours:
                    fight["outcome"] = "we died"
                    finished.append(open_fights.pop((rival, ours)))
                elif event["victim"] == rival:
                    fight["outcome"] = "rival died"
                    finished.append(open_fights.pop((rival, ours)))
    return [fight["outcome"] for fight in finished + list(open_fights.values())]


def bank_stats(state, seat) -> dict:
    prefix = f"B{seat}-"
    events = state.events
    deaths = [e for e in events if e["type"] == "death"]
    return {
        "vault": state.banks[seat].vault.cash,
        "collected": sum(e["amount"] for e in events if e["type"] == "collect" and e["ultima"].startswith(prefix)),
        "deaths": sum(1 for e in deaths if e["victim"].startswith(prefix)),
        "cash_lost_in_deaths": sum(e["loot"] + e["lost"] for e in deaths if e["victim"].startswith(prefix)),
        "kills": sum(1 for e in deaths if e["killer"] and e["killer"].startswith(prefix)),
        "loot": sum(e["loot"] for e in deaths if e["killer"] and e["killer"].startswith(prefix)),
        "day_end_loss": sum(e["amount"] for e in events if e["type"] == "day_end_loss" and e["ultima"].startswith(prefix)),
        "shots_fired": sum(1 for e in events if e["type"] == "shot" and e["shooter"].startswith(prefix)),
        "attacks": attacks_on(events, prefix),
    }


def play_week(job) -> dict:
    layout, seat, variant = job
    state = create_state_from_file(layout)
    brains = [Planner() for _ in range(rules.NUM_BANKS)]
    brains[(seat + 1) % rules.NUM_BANKS] = Hunter()
    brains[seat] = make_brain(variant, state, seat)
    started = time.time()
    play_game(state, brains)
    result = {"layout": layout, "seat": seat, "variant": variant, "seconds": time.time() - started,
              "vaults": [bank.vault.cash for bank in state.banks], "bank": bank_stats(state, seat)}
    if variant != "planner":
        tactician = brains[seat]
        fight_moves = [d for d in tactician.decisions if d["how"] == "fights"]   # not the "drives to help" ones
        result["decisions"] = len(fight_moves)
        result["moves"] = dict(Counter(move for d in fight_moves for move in d["moves"].values()))
        result["two_of_ours"] = sum(1 for d in fight_moves if len(d["moves"]) > 1)
        result["help_ticks"] = tactician.fight.help_ticks
        result["tactics_nodes"] = tactician.tactics_nodes
    return result


def all_jobs() -> list:
    return [(layout, seat, variant) for variant in VARIANTS for layout in LAYOUTS for seat in range(rules.NUM_BANKS)]


def mean_and_error(values) -> tuple[float, float]:
    """Mean, and its measuring error (standard error of the mean)."""
    if len(values) < 2:
        return statistics.mean(values), 0.0
    return statistics.mean(values), statistics.stdev(values) / len(values) ** 0.5


def show(label, rows, value):
    parts = []
    for size in ("all", "2 km", "2.5 km", "3 km"):
        values = [value(row) for row in rows if size == "all" or MAP_SIZE[row["layout"]] == size]
        mean, error = mean_and_error(values)
        parts.append(f"{size} {mean:+.0f} (error {error:.0f})")
    print(f"  {label}: " + ", ".join(parts))


def summarize(results):
    rows = {variant: {(r["layout"], r["seat"]): r for r in results if r["variant"] == variant} for variant in VARIANTS}
    planner = rows["planner"]
    for variant in VARIANTS[1:]:
        studied = list(rows[variant].values())
        if not studied:
            continue
        print(f"\nTactician ({variant}) minus a Planner in the same seat, same Hunter, per week:")
        for key in ("vault", "collected", "deaths", "cash_lost_in_deaths", "kills", "loot", "day_end_loss"):
            show(key, studied, lambda r, key=key: r["bank"][key] - planner[(r["layout"], r["seat"])]["bank"][key])
    for variant in VARIANTS:
        studied = list(rows[variant].values())
        if not studied:
            continue
        outcomes = Counter(outcome for r in studied for outcome in r["bank"]["attacks"])
        attacks = sum(outcomes.values())
        print(f"\n{variant}: {attacks / len(studied):.1f} attacks on the bank per week; "
              + ", ".join(f"{name} {count / attacks:.0%}" for name, count in outcomes.most_common()))
        if variant != "planner":
            moves = Counter()
            for r in studied:
                moves.update(r["moves"])
            total = sum(moves.values())
            decisions = sum(r["decisions"] for r in studied)
            print(f"  fight decisions per week {decisions / len(studied):.1f}, with two of ours "
                  f"{sum(r['two_of_ours'] for r in studied) / len(studied):.1f}, helper driving ticks "
                  f"{sum(r['help_ticks'] for r in studied) / len(studied):.1f}; moves "
                  + ", ".join(f"{m} {c / total:.0%}" for m, c in moves.most_common()))
            print(f"  seconds per week {statistics.mean(r['seconds'] for r in studied):.1f}, "
                  f"search nodes per week {statistics.mean(r['tactics_nodes'] for r in studied):.0f}")
    print(f"\nplanner seconds per week {statistics.mean(r['seconds'] for r in planner.values()):.1f}")


def main():
    started = time.time()
    with Pool() as pool:
        results = pool.map(play_week, all_jobs())
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps(results, indent=1))
    print(f"{len(results)} weeks in {time.time() - started:.0f} s")
    summarize(results)


if __name__ == "__main__":
    main()
