"""Stage 8 batch runner: the main experiment, 150 games.

30 layouts (10 each at 2, 2.5 and 3 km). For each layout a seeded random
base order of the 5 brains is drawn, then its 5 cyclic rotations are played:
in rotation r, seat s gets brain base[(s - r) % 5]. So every brain sits in
every seat on every layout (30 times per seat in all), and the neighbors
differ between layouts. Games are deterministic: the same layout and seats
always give the same game (shots and loot ties use dice seeded by the layout).

Each game is saved to experiments/output/batch/layout_XX_rotation_R.json.gz
with everything the metrics step (8.2) needs, because the brain objects are
gone after the game:
  layout, rotation, brains     the brain in each seat
  vaults                       final vault cash per seat
  events                       the full event log (day end events hold the vault cash of each day)
  decisions                    per seat: day, tick, Ultima and label (how) of every logged decision
  thinking                     per seat: search nodes of the brain's own method and of the shared base,
                               and seconds spent deciding
  extras                       per seat: the brain's own counters (personality stats)

Run from the repository folder:  python -m experiments.batch
Only some layouts (a quick check):  python -m experiments.batch --layouts 1 2
"""

import argparse
import gzip
import json
import random
import time
from multiprocessing import Pool
from pathlib import Path

from app.make_replay import BRAINS, LAYOUT_NUMBERS
from engine import rules
from engine.runner import play_game
from engine.state import create_state_from_file

BRAIN_NAMES = ("Planner", "Hunter", "Tactician", "Strategist", "Convoy")
EXPERIMENT_SEED = 2026           # draws each layout's base order; fixed so the batch can be repeated
OUTPUT_DIR = Path(__file__).resolve().parent / "output" / "batch"


def base_order(layout: int) -> list[str]:
    """The layout's seeded random order of the 5 brains (its rotation 0)."""
    order = list(BRAIN_NAMES)
    random.Random(f"base-order-{EXPERIMENT_SEED}-{layout}").shuffle(order)
    return order


def seat_brains(layout: int, rotation: int) -> list[str]:
    order = base_order(layout)
    return [order[(seat - rotation) % rules.NUM_BANKS] for seat in range(rules.NUM_BANKS)]


def all_jobs(layouts=LAYOUT_NUMBERS) -> list[tuple[int, int]]:
    return [(layout, rotation) for layout in layouts for rotation in range(rules.NUM_BANKS)]


def time_decisions(brain) -> None:
    """Make the brain add the seconds each decide() call takes to brain.think_seconds."""
    brain.think_seconds = 0.0
    decide = brain.decide

    def timed_decide(view):
        started = time.perf_counter()
        orders = decide(view)
        brain.think_seconds += time.perf_counter() - started
        return orders

    brain.decide = timed_decide


def own_method_nodes(brain) -> int:
    """Search nodes of the brain's own method (CLAUDE.md, thinking limit). The Planner has none: it is the shared base."""
    if brain.name == "Planner":
        return 0
    if brain.name == "Hunter":
        return brain.hunt_nodes
    if brain.name == "Tactician":
        return brain.tactics_nodes
    if brain.name == "Strategist":
        return brain.strategy_nodes
    if brain.name == "Convoy":
        return brain.meeting_nodes
    raise ValueError(f"No own method known for {brain.name}")


def shared_base_nodes(brain) -> int:
    """Search nodes of the shared base: the CSP and the route searches for driving, exploring, measuring and shopping."""
    nodes = (brain.csp_nodes + brain.measure_nodes + brain.driver.search_nodes
             + brain.explorer.search_nodes + brain.shopper.search_nodes)
    if brain.name == "Hunter":
        nodes += brain.hunter_shopper.search_nodes
    if brain.name == "Convoy":
        nodes += brain.safe_driver.search_nodes
    return nodes


def brain_extras(brain) -> dict:
    """Each brain's own counters, for the personality stats."""
    if brain.name == "Hunter":
        return {"hunter time": dict(brain.hunter_time)}
    if brain.name == "Tactician":
        fight_moves = [d for d in brain.decisions if d["how"] == "fights"]
        return {"fight decisions": len(fight_moves),
                "fight decisions with two of ours": sum(1 for d in fight_moves if len(d["moves"]) > 1),
                "help ticks": brain.fight.help_ticks,
                "leaf states": brain.fight.search.leaf_states,
                "hard stops": brain.fight.search.hard_stops}
    if brain.name == "Convoy":
        return dict(brain.stats)
    return {}


def play_one(job: tuple[int, int]) -> dict:
    layout, rotation = job
    names = seat_brains(layout, rotation)
    state = create_state_from_file(layout)
    brains = [BRAINS[name]() for name in names]
    for brain in brains:
        time_decisions(brain)
    started = time.time()
    play_game(state, brains)
    return {
        "layout": layout,
        "rotation": rotation,
        "size_m": state.layout.size_m,
        "brains": names,
        "seconds": time.time() - started,
        "vaults": [bank.vault.cash for bank in state.banks],
        "events": state.events,
        "decisions": [[{"day": d["day"], "tick": d["tick"], "ultima": d["ultima"], "how": d["how"]}
                       for d in brain.decision_log()] for brain in brains],
        "thinking": [{"own method nodes": own_method_nodes(brain), "shared base nodes": shared_base_nodes(brain),
                      "seconds": brain.think_seconds} for brain in brains],
        "extras": [brain_extras(brain) for brain in brains],
    }


def game_path(layout: int, rotation: int, output_dir: Path = OUTPUT_DIR) -> Path:
    return output_dir / f"layout_{layout:02d}_rotation_{rotation}.json.gz"


def run_and_save(job: tuple[int, int], output_dir: Path = OUTPUT_DIR) -> dict:
    """Play one game, save it, and return a short line for the progress print."""
    game = play_one(job)
    with gzip.open(game_path(*job, output_dir), "wt", encoding="utf-8") as file:
        json.dump(game, file)
    return {"layout": game["layout"], "rotation": game["rotation"], "seconds": game["seconds"]}


def load_game(layout: int, rotation: int, output_dir: Path = OUTPUT_DIR) -> dict:
    with gzip.open(game_path(layout, rotation, output_dir), "rt", encoding="utf-8") as file:
        return json.load(file)


def main() -> None:
    parser = argparse.ArgumentParser(description="Play the 150 game experiment (30 layouts x 5 rotations).")
    parser.add_argument("--layouts", type=int, nargs="+", default=list(LAYOUT_NUMBERS))
    layouts = parser.parse_args().layouts
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    jobs = all_jobs(layouts)
    started = time.time()
    with Pool() as pool:
        for done, result in enumerate(pool.imap_unordered(run_and_save, jobs), start=1):
            print(f"{done}/{len(jobs)} layout {result['layout']} rotation {result['rotation']} "
                  f"({result['seconds']:.0f} s)", flush=True)
    print(f"{len(jobs)} games in {time.time() - started:.0f} s, saved to {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
