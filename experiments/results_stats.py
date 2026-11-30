"""Stage 8 step 3: statistics of the 150 games.

Every comparison is paired by layout: each brain's value on a layout is
its average over the layout's 5 seat rotations, so every brain played
every seat there (CLAUDE.md, Experiments). That gives 30 paired values per
brain (10 per map size).

  summary       per brain and metric: mean, min and max over the 150 games,
                and the 95 percent confidence interval of the mean from the
                30 layout averages (t distribution)
  friedman      do the 5 brains differ at all? (30 layouts x 5 brains)
  wilcoxon      each of the 10 brain pairs, signed rank test on the 30
                layout averages, p values with the Holm correction
  by_map_size   per map size: each brain's vault minus the average of the
                5 banks of the same game, mean and 95 percent interval over
                its 10 layouts (the key question: crowded and quiet maps)
  who_robs_whom loot per game, robbing brain (row) from robbed brain (column)

Run from the repository folder:  python -m experiments.results_stats
Needs the saved games (python -m experiments.batch). Results go to
experiments/output/statistics.json and a summary is printed.
"""

import itertools
import json
import statistics
from collections import defaultdict
from pathlib import Path

from scipy import stats

from experiments.batch import BRAIN_NAMES, all_jobs, load_game
from experiments.metrics import all_rows, bank_of

METRICS = ("vault", "vault_vs_game", "rank", "collected", "loot", "cash_lost", "kills", "deaths",
           "fights_started", "fights_won", "own_method_nodes", "shared_base_nodes", "think_seconds")
MAP_SIZES_KM = (2.0, 2.5, 3.0)
OUTPUT = Path(__file__).resolve().parent / "output" / "statistics.json"


def add_derived(rows: list[dict]) -> None:
    """Columns worked out from the table: what a bank lost on the road, and its vault against its game."""
    game_vaults = defaultdict(list)
    for row in rows:
        game_vaults[(row["layout"], row["rotation"])].append(row["vault"])
    for row in rows:
        row["cash_lost"] = row["stolen_from_us"] + row["destroyed"] + row["day_end_loss"]
        row["vault_vs_game"] = row["vault"] - statistics.mean(game_vaults[(row["layout"], row["rotation"])])


def layout_averages(rows: list[dict], metric: str) -> dict:
    """brain -> {layout: the brain's average over that layout's rotations}."""
    values = defaultdict(lambda: defaultdict(list))
    for row in rows:
        values[row["brain"]][row["layout"]].append(row[metric])
    return {brain: {layout: statistics.mean(v) for layout, v in by_layout.items()}
            for brain, by_layout in values.items()}


def confidence_interval(values: list[float], level: float = 0.95) -> tuple[float, float]:
    mean = statistics.mean(values)
    half = stats.t.ppf((1 + level) / 2, len(values) - 1) * statistics.stdev(values) / len(values) ** 0.5
    return mean - half, mean + half


def holm(p_values: list[float]) -> list[float]:
    """Holm's step down correction: the smallest p times m, the next times m - 1, ..., never decreasing."""
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted = [0.0] * len(p_values)
    running_max = 0.0
    for rank, i in enumerate(order):
        running_max = max(running_max, (len(p_values) - rank) * p_values[i])
        adjusted[i] = min(1.0, running_max)
    return adjusted


def summary(rows: list[dict]) -> dict:
    result = {}
    for metric in METRICS:
        averages = layout_averages(rows, metric)
        result[metric] = {}
        for brain in BRAIN_NAMES:
            games = [row[metric] for row in rows if row["brain"] == brain]
            low, high = confidence_interval(list(averages[brain].values()))
            result[metric][brain] = {"mean": statistics.mean(games), "min": min(games), "max": max(games),
                                     "ci_low": low, "ci_high": high}
    return result


def paired_tests(rows: list[dict], metric: str) -> dict:
    averages = layout_averages(rows, metric)
    layouts = sorted(averages[BRAIN_NAMES[0]])
    columns = [[averages[brain][layout] for layout in layouts] for brain in BRAIN_NAMES]
    friedman = stats.friedmanchisquare(*columns)
    pairs = list(itertools.combinations(range(len(BRAIN_NAMES)), 2))
    p_values = [stats.wilcoxon(columns[a], columns[b]).pvalue for a, b in pairs]
    wilcoxon = []
    for (a, b), p, p_holm in zip(pairs, p_values, holm(p_values)):
        differences = [x - y for x, y in zip(columns[a], columns[b])]
        wilcoxon.append({"brains": [BRAIN_NAMES[a], BRAIN_NAMES[b]], "mean_difference": statistics.mean(differences),
                         "first_better_on_layouts": sum(1 for d in differences if d > 0),
                         "p": p, "p_holm": p_holm})
    return {"friedman": {"statistic": friedman.statistic, "p": friedman.pvalue}, "wilcoxon": wilcoxon}


def by_map_size(rows: list[dict]) -> dict:
    result = {}
    for size in MAP_SIZES_KM:
        size_rows = [row for row in rows if row["map_km"] == size]
        averages = layout_averages(size_rows, "vault_vs_game")
        result[f"{size} km"] = {}
        for brain in BRAIN_NAMES:
            values = list(averages[brain].values())
            low, high = confidence_interval(values)
            result[f"{size} km"][brain] = {"mean": statistics.mean(values), "ci_low": low, "ci_high": high}
        columns = [list(averages[brain].values()) for brain in BRAIN_NAMES]
        result[f"{size} km"]["friedman_p"] = stats.friedmanchisquare(*columns).pvalue
    return result


def who_robs_whom(games: list[dict]) -> dict:
    """Mean loot per game: robber brain -> robbed brain -> cash."""
    loot = {robber: {robbed: 0.0 for robbed in BRAIN_NAMES} for robber in BRAIN_NAMES}
    for game in games:
        for event in game["events"]:
            if event["type"] == "death" and event["killer"] is not None:
                robber = game["brains"][bank_of(event["killer"])]
                robbed = game["brains"][bank_of(event["victim"])]
                loot[robber][robbed] += event["loot"]
    return {robber: {robbed: cash / len(games) for robbed, cash in row.items()} for robber, row in loot.items()}


def main() -> None:
    rows = all_rows()
    add_derived(rows)
    games = [load_game(layout, rotation) for layout, rotation in all_jobs()]
    result = {"summary": summary(rows), "vault": paired_tests(rows, "vault"), "rank": paired_tests(rows, "rank"),
              "by_map_size": by_map_size(rows), "who_robs_whom": who_robs_whom(games)}
    OUTPUT.write_text(json.dumps(result, indent=1))
    show(result)


def show(result: dict) -> None:
    print("Per brain: mean over 150 games [95% interval from 30 layout averages] (min to max)")
    for metric in ("vault", "vault_vs_game", "rank", "loot", "cash_lost", "kills", "deaths", "think_seconds"):
        print(f"  {metric}")
        for brain, s in result["summary"][metric].items():
            print(f"    {brain:10} {s['mean']:9.1f} [{s['ci_low']:.1f}, {s['ci_high']:.1f}] ({s['min']:.0f} to {s['max']:.0f})")
    for metric in ("vault", "rank"):
        tests = result[metric]
        print(f"\n{metric}: Friedman p = {tests['friedman']['p']:.4f}")
        for pair in tests["wilcoxon"]:
            a, b = pair["brains"]
            print(f"  {a} minus {b}: {pair['mean_difference']:+.1f}, first ahead on {pair['first_better_on_layouts']}/30, "
                  f"p {pair['p']:.4f}, Holm {pair['p_holm']:.4f}")
    print("\nVault minus the game's average, by map size [95% interval over 10 layouts]")
    for size, brains in result["by_map_size"].items():
        print(f"  {size} (Friedman p = {brains['friedman_p']:.4f})")
        for brain in BRAIN_NAMES:
            s = brains[brain]
            print(f"    {brain:10} {s['mean']:+7.0f} [{s['ci_low']:+.0f}, {s['ci_high']:+.0f}]")
    print("\nWho robs whom: loot per game, row robs column")
    print("  " + " " * 10 + "".join(f"{b:>11}" for b in BRAIN_NAMES))
    for robber, row in result["who_robs_whom"].items():
        print(f"  {robber:10}" + "".join(f"{row[b]:11.1f}" for b in BRAIN_NAMES))


if __name__ == "__main__":
    main()
