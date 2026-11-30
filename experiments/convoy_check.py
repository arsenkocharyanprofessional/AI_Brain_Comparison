"""Convoy part 4: how the Convoy does against a Planner in the same seat (45 weeks).

The same weeks as the Tactician's and Strategist's checks
(experiments/tactician_check.py): layouts 1 to 3, 11 to 13 and 21 to 23,
the studied bank in each of the 5 seats, the Hunter in the next seat (the
bank that attacks), Planners in the other three. The same weeks with a
Planner as the studied bank give the comparison seat by seat.

Variants of the studied bank:
  planner        a Planner (the comparison)
  normal         the Convoy as built
  free_armor     the Convoy, every Ultima with armor tier 1 from Monday
  free_speed     the Convoy, every Ultima with speed tier 1 from Monday
  courier_cargo  the Convoy, only the courier with cargo tier 1 from Monday

The free variants minus the Convoy as built, divided by the Ultimas that
got the upgrade, say what one tier 1 upgrade is worth to it per week.

Run from the repository folder:  python -m experiments.convoy_check
Results go to experiments/output/convoy_check.json and a summary is printed.
"""

import json
import statistics
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

from brains.convoy import Convoy
from brains.hunter import Hunter
from brains.planner import Planner
from engine import rules
from engine.runner import play_game
from engine.state import create_state_from_file
from experiments.tactician_check import LAYOUTS, bank_stats, mean_and_error, show

VARIANTS = ("planner", "normal", "free_armor", "free_speed", "courier_cargo")
FREE_UPGRADES = {"free_armor": ("armor", rules.ULTIMAS_PER_BANK), "free_speed": ("speed", rules.ULTIMAS_PER_BANK),
                 "courier_cargo": ("cargo", 1)}          # variant -> (upgrade, how many Ultimas get it)
OUTPUT = Path(__file__).resolve().parent / "output" / "convoy_check.json"


def make_brain(variant, state, seat):
    if variant == "planner":
        return Planner()
    if variant in FREE_UPGRADES:
        upgrade, count = FREE_UPGRADES[variant]
        for ultima in state.banks[seat].ultimas[-count:]:     # the courier is the last Ultima
            ultima.upgrades[upgrade] = 1
    return Convoy()


def play_week(job) -> dict:
    layout, seat, variant = job
    state = create_state_from_file(layout)
    brains = [Planner() for _ in range(rules.NUM_BANKS)]
    hunter_seat = (seat + 1) % rules.NUM_BANKS
    brains[hunter_seat] = Hunter()
    brains[seat] = make_brain(variant, state, seat)
    started = time.time()
    play_game(state, brains)
    prefix = f"B{seat}-"
    result = {"layout": layout, "seat": seat, "variant": variant, "seconds": time.time() - started,
              "vaults": [bank.vault.cash for bank in state.banks], "bank": bank_stats(state, seat),
              "handover_events": sum(1 for e in state.events if e["type"] == "handover" and e["ultima"].startswith(prefix)),
              "buys": dict(Counter(e["upgrade"] for e in state.events
                                   if e["type"] == "buy" and e["ultima"].startswith(prefix)))}
    if variant != "planner":
        convoy = brains[seat]
        result["stats"] = dict(convoy.stats)
        result["meeting_nodes"] = convoy.meeting_nodes
        result["given_up"] = dict(Counter(d["text"].split(": ")[-1] for d in convoy.decisions
                                          if d["how"].startswith("gives up")))
    return result


def all_jobs() -> list:
    return [(layout, seat, variant) for variant in VARIANTS for layout in LAYOUTS for seat in range(rules.NUM_BANKS)]


def summarize(results):
    rows = {variant: {(r["layout"], r["seat"]): r for r in results if r["variant"] == variant} for variant in VARIANTS}
    planner, normal = rows["planner"], rows["normal"]
    keys = ("vault", "collected", "deaths", "cash_lost_in_deaths", "kills", "loot", "day_end_loss")
    studied = list(normal.values())
    print("\nConvoy minus a Planner in the same seat, same Hunter, per week:")
    for key in keys:
        show(key, studied, lambda r, key=key: r["bank"][key] - planner[(r["layout"], r["seat"])]["bank"][key])
    ahead = sum(1 for r in studied if r["bank"]["vault"] > planner[(r["layout"], r["seat"])]["bank"]["vault"])
    print(f"  ahead of the Planner in {ahead} of {len(studied)} weeks")
    for variant, (upgrade, count) in FREE_UPGRADES.items():
        print(f"\n{variant} minus the Convoy as built, per week ({upgrade} tier 1 on {count} Ultima(s)):")
        for key in ("vault", "collected", "deaths", "cash_lost_in_deaths", "day_end_loss"):
            show(key, rows[variant].values(),
                 lambda r, key=key: r["bank"][key] - normal[(r["layout"], r["seat"])]["bank"][key])
        show("vault per upgraded Ultima", rows[variant].values(),
             lambda r: (r["bank"]["vault"] - normal[(r["layout"], r["seat"])]["bank"]["vault"]) / count)
    for variant in VARIANTS:
        weeks = len(rows[variant])
        buys = Counter()
        for r in rows[variant].values():
            buys.update(r["buys"])
        print(f"\n{variant}: buys per week " + ", ".join(f"{k} {v / weeks:.2f}" for k, v in buys.most_common())
              + f"; seconds per week {statistics.mean(r['seconds'] for r in rows[variant].values()):.1f}")
        if variant == "planner":
            continue
        stats, given_up = Counter(), Counter()
        for r in rows[variant].values():
            stats.update(r["stats"])
            given_up.update(r["given_up"])
        print("  per week: " + ", ".join(f"{k} {v / weeks:.1f}" for k, v in sorted(stats.items()))
              + f", meeting search nodes {statistics.mean(r['meeting_nodes'] for r in rows[variant].values()):.0f}")
        print("  given up, all weeks: " + (", ".join(f"{k} {v}" for k, v in given_up.most_common()) or "none"))
        weeks_with_rescue = sum(1 for r in rows[variant].values() if r["stats"].get("rescue handovers"))
        print(f"  weeks with at least one rescue handover: {weeks_with_rescue} of {weeks}")
    mean, error = mean_and_error([r["bank"]["vault"] for r in studied])
    print(f"\nConvoy vault per week {mean:.0f} (error {error:.0f})")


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
