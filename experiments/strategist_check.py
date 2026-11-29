"""Strategist part 3: how the Strategist does against a Planner in the same seat (45 weeks).

The same weeks as the Tactician's check (experiments/tactician_check.py):
layouts 1 to 3, 11 to 13 and 21 to 23, the studied bank in each of the 5
seats, the Hunter in the next seat (the bank that attacks), Planners in the
other three (peaceful banks with loaded Ultimas to rob). The same weeks
with a Planner as the studied bank give the comparison seat by seat.

Variants of the studied bank:
  planner      a Planner (the comparison)
  normal       the Strategist as built
  no_routes    the Strategist without safer routes (street costs are plain lengths)
  free_armor   the Strategist, every Ultima with armor tier 1 from Monday

Run from the repository folder:  python -m experiments.strategist_check
Results go to experiments/output/strategist_check.json and a summary is printed.
"""

import json
import statistics
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

from brains.hunter import Hunter
from brains.planner import Planner
from brains.strategist import CHASE_TICKS, Strategist
from engine import rules
from engine.runner import play_game
from engine.state import create_state_from_file
from experiments.tactician_check import (FIGHT_GAP_TICKS, LAYOUTS, bank_stats, mean_and_error, show,
                                         week_tick)

VARIANTS = ("planner", "normal", "no_routes", "free_armor")
OUTPUT = Path(__file__).resolve().parent / "output" / "strategist_check.json"


def make_brain(variant, state, seat):
    if variant == "planner":
        return Planner()
    brain = Strategist()
    if variant == "no_routes":
        brain.route_danger_weight = 0.0
    if variant == "free_armor":
        for ultima in state.banks[seat].ultimas:
            ultima.upgrades["armor"] = 1
    return brain


def fights_we_started(events, prefix) -> list:
    """How every fight our bank started ended: our first shot at a rival with no shot between them for 20 ticks."""
    last_shot = {}
    started = []                  # (our Ultima, rival, week tick)
    for event in events:
        if event["type"] != "shot":
            continue
        tick = week_tick(event)
        pair = frozenset((event["shooter"], event["target"]))
        if tick - last_shot.get(pair, -10**6) > FIGHT_GAP_TICKS and event["shooter"].startswith(prefix):
            started.append((event["shooter"], event["target"], tick))
        last_shot[pair] = tick
    deaths = [e for e in events if e["type"] == "death"]
    outcomes = []
    for ours, rival, tick in started:
        soon = [e for e in deaths if tick <= week_tick(e) <= tick + FIGHT_GAP_TICKS]
        if any(e["victim"] == rival for e in soon):
            outcomes.append("rival died")
        elif any(e["victim"] == ours for e in soon):
            outcomes.append("we died")
        else:
            outcomes.append("both lived")
    return outcomes


def play_week(job) -> dict:
    layout, seat, variant = job
    state = create_state_from_file(layout)
    brains = [Planner() for _ in range(rules.NUM_BANKS)]
    hunter_seat = (seat + 1) % rules.NUM_BANKS
    brains[hunter_seat] = Hunter()
    brains[seat] = make_brain(variant, state, seat)
    started = time.time()
    play_game(state, brains)
    vaults = [bank.vault.cash for bank in state.banks]
    result = {"layout": layout, "seat": seat, "variant": variant, "seconds": time.time() - started,
              "vaults": vaults, "hunter_vault": vaults[hunter_seat], "bank": bank_stats(state, seat),
              "started": fights_we_started(state.events, f"B{seat}-"),
              "buys": dict(Counter(e["upgrade"] for e in state.events
                                   if e["type"] == "buy" and e["ultima"].startswith(f"B{seat}-")))}
    if variant != "planner":
        strategist = brains[seat]
        result["decisions"] = len(strategist.decisions)
        result["targets"] = dict(Counter("Hunter" if int(d["target"][1]) == hunter_seat else "Planner"
                                         for d in strategist.decisions))
        result["negative_but_better"] = sum(1 for d in strategist.decisions if d["attack_value"] < 0)
        result["chase_ticks"] = strategist.chase_ticks
        result["strategy_nodes"] = strategist.strategy_nodes
        result["aggression_of_hunter"] = strategist.beliefs.aggression(hunter_seat)
    return result


def all_jobs() -> list:
    return [(layout, seat, variant) for variant in VARIANTS for layout in LAYOUTS for seat in range(rules.NUM_BANKS)]


def summarize(results):
    rows = {variant: {(r["layout"], r["seat"]): r for r in results if r["variant"] == variant} for variant in VARIANTS}
    planner = rows["planner"]
    keys = ("vault", "collected", "deaths", "cash_lost_in_deaths", "kills", "loot", "day_end_loss", "shots_fired")
    for variant in VARIANTS[1:]:
        studied = list(rows[variant].values())
        print(f"\nStrategist ({variant}) minus a Planner in the same seat, same Hunter, per week:")
        for key in keys:
            show(key, studied, lambda r, key=key: r["bank"][key] - planner[(r["layout"], r["seat"])]["bank"][key])
        show("Hunter's vault", studied, lambda r: r["hunter_vault"] - planner[(r["layout"], r["seat"])]["hunter_vault"])
        ahead = sum(1 for r in studied if r["bank"]["vault"] > planner[(r["layout"], r["seat"])]["bank"]["vault"])
        print(f"  ahead of the Planner in {ahead} of {len(studied)} weeks")
    for variant in ("no_routes", "free_armor"):
        studied = list(rows[variant].values())
        print(f"\n{variant} minus the Strategist as built, per week:")
        for key in ("vault", "deaths", "cash_lost_in_deaths", "loot"):
            show(key, studied, lambda r, key=key: r["bank"][key] - rows["normal"][(r["layout"], r["seat"])]["bank"][key])
    for variant in VARIANTS:
        studied = list(rows[variant].values())
        weeks = len(studied)
        attacks = Counter(o for r in studied for o in r["bank"]["attacks"])
        started = Counter(o for r in studied for o in r["started"])
        # attacks_on also opens a fight when a rival answers one of our attacks, so for an
        # attacking bank this counts its own fights too.
        print(f"\n{variant}: fights opened by a rival's shot {sum(attacks.values()) / weeks:.1f} a week ("
              + ", ".join(f"{k} {v / max(1, sum(attacks.values())):.0%}" for k, v in attacks.most_common())
              + f"); started {sum(started.values()) / weeks:.1f} fights a week ("
              + ", ".join(f"{k} {v / max(1, sum(started.values())):.0%}" for k, v in started.most_common()) + ")")
        buys = Counter()
        for r in studied:
            buys.update(r["buys"])
        print(f"  buys per week: " + ", ".join(f"{k} {v / weeks:.2f}" for k, v in buys.most_common())
              + f"; seconds per week {statistics.mean(r['seconds'] for r in studied):.1f}")
        if variant != "planner":
            decisions = sum(r["decisions"] for r in studied)
            targets = Counter()
            for r in studied:
                targets.update(r["targets"])
            print(f"  attack decisions per week {decisions / weeks:.1f} (on " + ", ".join(
                f"{k} {v / max(1, decisions):.0%}" for k, v in targets.most_common())
                + f"), negative but better than avoiding {sum(r['negative_but_better'] for r in studied) / weeks:.1f}, "
                f"chase ticks per attack {sum(r['chase_ticks'] for r in studied) / max(1, decisions):.1f} "
                f"(at most {CHASE_TICKS}), table states per week "
                f"{statistics.mean(r['strategy_nodes'] for r in studied):.0f}, Hunter's aggression on Friday "
                f"{statistics.mean(r['aggression_of_hunter'] for r in studied):.0%}")
    mean, error = mean_and_error([r["bank"]["vault"] for r in rows["normal"].values()])
    print(f"\nStrategist vault per week {mean:.0f} (error {error:.0f})")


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
