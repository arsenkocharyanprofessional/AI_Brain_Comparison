"""Week statistics for balancing: what each of the 5 brains did, all in the same games.

The 5 brains play together: Planner, Hunter, Tactician, Strategist, Convoy.
Rotation r puts brain number (seat - r) of that list in each seat, so over
the 5 rotations every brain sits in every seat. Layouts 1 to 3, 11 to 13
and 21 to 23 with all 5 rotations give 45 weeks. Layout 1, rotation 0 is
the replay week made with:
  python -m app.make_replay --layout 1 --brains Planner Hunter Tactician Strategist Convoy

Per brain and week: cash (vault, collected, loot, lost in deaths, day end
losses, shop and ammo spending), fights (started, attacked by a rival, how
they ended, shots, hits, kills, deaths), what the decision log says (fled,
repaired), purchases, and each brain's own counts (Hunter attacks,
Tactician help, Strategist attacks, Convoy handovers and rescues).

Run from the repository folder:  python -m experiments.week_stats
Results go to experiments/output/week_stats.json and a summary is printed.
"""

import json
import statistics
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

from app.make_replay import BRAINS
from engine import rules
from engine.runner import play_game
from engine.state import create_state_from_file
from experiments.tactician_check import FIGHT_GAP_TICKS, LAYOUTS, bank_stats, mean_and_error, week_tick

BRAIN_ORDER = ("Planner", "Hunter", "Tactician", "Strategist", "Convoy")
REPLAY_WEEK = (1, 0)      # layout, rotation
OUTPUT = Path(__file__).resolve().parent / "output" / "week_stats.json"


def seat_brains(rotation: int) -> list[str]:
    return [BRAIN_ORDER[(seat - rotation) % rules.NUM_BANKS] for seat in range(rules.NUM_BANKS)]


def fights_started(events, prefix: str, by_us: bool) -> list:
    """How each fight started by us (or by a rival against us) ended.

    A fight starts with a shot between two Ultimas of different banks after
    FIGHT_GAP_TICKS without shots between them (CLAUDE.md, fight definition).
    Shooting back is part of the fight the other side started.
    """
    last_shot = {}
    started = []                  # (our Ultima, rival, week tick)
    for event in events:
        if event["type"] != "shot":
            continue
        tick = week_tick(event)
        shooter, target = event["shooter"], event["target"]
        pair = frozenset((shooter, target))
        is_new = tick - last_shot.get(pair, -10**6) > FIGHT_GAP_TICKS
        last_shot[pair] = tick
        if is_new and by_us and shooter.startswith(prefix):
            started.append((shooter, target, tick))
        elif is_new and not by_us and target.startswith(prefix) and not shooter.startswith(prefix):
            started.append((target, shooter, tick))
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


def brain_stats(state, seat, brain, names) -> dict:
    """names: the brain playing each seat, for who killed whom."""
    prefix = f"B{seat}-"
    events = [e for e in state.events if (e.get("ultima") or e.get("shooter") or "").startswith(prefix)]
    decisions = Counter(d["how"] for d in brain.decision_log())
    bank = bank_stats(state, seat)
    started = Counter(fights_started(state.events, prefix, by_us=True))
    attacked = Counter(fights_started(state.events, prefix, by_us=False))
    stats = {
        "vault": bank["vault"], "collected": bank["collected"], "loot": bank["loot"],
        "cash lost in deaths": bank["cash_lost_in_deaths"], "day end losses": bank["day_end_loss"],
        "spent in shops": sum(e["price"] for e in events if e["type"] == "buy"),
        "spent on ammo": sum(e["cost"] for e in events if e["type"] == "ammo_bought"),
        "fights started": sum(started.values()),
        "started: rival died": started["rival died"], "started: we died": started["we died"],
        "started: both lived": started["both lived"],
        "attacked by a rival": sum(attacked.values()),
        "attacked: we died": attacked["we died"], "attacked: rival died": attacked["rival died"],
        "attacked: both lived": attacked["both lived"],
        "shots fired": bank["shots_fired"], "hits": sum(1 for e in events if e["type"] == "shot" and e["hit"]),
        "kills": bank["kills"], "deaths": bank["deaths"],
        "fled home": decisions["flees home"], "repaired at the vault": decisions["repairs at the vault"],
        "trips planned": decisions["plans a trip"],
        "handovers": sum(1 for e in events if e["type"] == "handover"),
        "cash handed over": sum(e["amount"] for e in events if e["type"] == "handover"),
    }
    for victim_brain in BRAIN_ORDER:
        stats[f"killed {victim_brain} Ultimas"] = sum(
            1 for e in state.events if e["type"] == "death" and e["killer"] and e["killer"].startswith(prefix)
            and names[int(e["victim"][1])] == victim_brain)
    for event in events:
        if event["type"] == "buy":
            key = f"bought {event['upgrade']} tier {event['tier']}"
            stats[key] = stats.get(key, 0) + 1
    if brain.name == "Hunter":
        for how in ("intercepts", "chases", "attacks"):
            stats[f"hunter decisions: {how}"] = decisions[how]
    if brain.name == "Tactician":
        stats["drives to help a teammate"] = decisions["drives to help"]
        fight_moves = [d for d in brain.decisions if d["how"] == "fights"]
        stats["fight decisions"] = len(fight_moves)
        stats["fight decisions with two of ours"] = sum(1 for d in fight_moves if len(d["moves"]) > 1)
    if brain.name == "Strategist":
        stats["attack decisions"] = decisions["attacks"]
    if brain.name == "Convoy":
        for key in ("meetings", "handovers", "cash handed over", "rescues", "rescue handovers", "cash rescued"):
            stats[f"convoy {key}"] = brain.stats[key]
    return stats


def play_week(job) -> dict:
    layout, rotation = job
    names = seat_brains(rotation)
    state = create_state_from_file(layout)
    brains = [BRAINS[name]() for name in names]
    started = time.time()
    play_game(state, brains)
    seconds = time.time() - started
    return {"layout": layout, "rotation": rotation, "seconds": seconds,
            "brains": {name: brain_stats(state, seat, brain, names)
                       for seat, (name, brain) in enumerate(zip(names, brains))}}


def summary(weeks) -> dict:
    """Per brain and stat: mean and measuring error over the weeks (a stat missing in a week counts 0)."""
    result = {}
    for name in BRAIN_ORDER:
        keys = sorted({key for week in weeks for key in week["brains"][name]})
        result[name] = {}
        for key in keys:
            values = [week["brains"][name].get(key, 0) for week in weeks]
            mean, error = mean_and_error(values)
            result[name][key] = {"mean": mean, "error": error}
    return result


def main():
    started = time.time()
    jobs = [(layout, rotation) for layout in LAYOUTS for rotation in range(rules.NUM_BANKS)]
    with Pool() as pool:
        weeks = pool.map(play_week, jobs)
    replay_week = next(w for w in weeks if (w["layout"], w["rotation"]) == REPLAY_WEEK)
    result = {"brains": BRAIN_ORDER, "replay_week": replay_week, "average": summary(weeks), "weeks": weeks}
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=1))
    print(f"{len(weeks)} weeks in {time.time() - started:.0f} s; "
          f"{statistics.mean(w['seconds'] for w in weeks):.0f} s a week")
    for name in BRAIN_ORDER:
        print(f"\n{name}: replay week / average of {len(weeks)} weeks (error)")
        for key, value in result["average"][name].items():
            mine = replay_week["brains"][name].get(key, 0)
            print(f"  {key}: {mine:.0f} / {value['mean']:.1f} ({value['error']:.1f})")


if __name__ == "__main__":
    main()
