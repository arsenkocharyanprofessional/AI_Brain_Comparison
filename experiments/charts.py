"""Stage 8 step 4: charts of the 150 games for the report and the dashboard.

Each chart answers one question of the report:
  1_vault_vs_game.png     Which brain ends with the most cash? (vault minus the
                          average of its game, mean and 95 percent interval)
  2_map_size.png          Does it depend on how crowded the map is? (the same,
                          per map size: the key question)
  3_cash_by_day.png       How does the gap build up over the week? (vault at
                          each day end minus the game's average)
  4_who_robs_whom.png     Who takes cash from whom? (loot per game)
  5_thinking_time.png     What does each brain's thinking cost? (seconds a week)

Images go to docs/figures (committed, for the report). The numbers behind
them go to app/static/data/results.json (committed) for the website's results page.

Run from the repository folder after the batch and the statistics:
  python -m experiments.batch          (once, about 30 minutes)
  python -m experiments.results_stats  (writes statistics.json)
  python -m experiments.charts
"""

import json
import statistics
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")                   # files only, no window
import matplotlib.pyplot as plt

from engine import rules
from experiments.batch import BRAIN_NAMES
from experiments.metrics import all_rows
from experiments.results_stats import OUTPUT as STATISTICS, MAP_SIZES_KM, add_derived, confidence_interval

FIGURES = Path(__file__).resolve().parent.parent / "docs" / "figures"
# Committed, so the website shows the results on a fresh copy of the project.
DASHBOARD = Path(__file__).resolve().parent.parent / "app" / "static" / "data" / "results.json"

# One fixed colour per brain, the same as on the website and in Arsen's robot pictures
# (slightly deeper shades than the site's, so they read well on white paper).
BRAIN_COLOURS = {"Planner": "#2f74e8", "Hunter": "#e0262b", "Tactician": "#f08a12",
                 "Strategist": "#8a52e6", "Convoy": "#1fae5f"}
TEXT = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e6e6e6"


def style(ax, title: str, subtitle: str) -> None:
    ax.set_title(title, loc="left", fontsize=13, color=TEXT, pad=22)
    ax.text(0, 1.02, subtitle, transform=ax.transAxes, fontsize=9.5, color=TEXT_SECONDARY)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=TEXT_SECONDARY, labelsize=9.5)
    ax.set_axisbelow(True)


def save(fig, name: str) -> None:
    fig.savefig(FIGURES / name, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def vault_vs_game(stats: dict) -> dict:
    values = stats["summary"]["vault_vs_game"]
    order = sorted(BRAIN_NAMES, key=lambda brain: values[brain]["mean"])
    fig, ax = plt.subplots(figsize=(7, 3.6))
    for y, brain in enumerate(order):
        s = values[brain]
        ax.plot([s["ci_low"], s["ci_high"]], [y, y], color=BRAIN_COLOURS[brain], linewidth=2, solid_capstyle="round")
        ax.plot(s["mean"], y, "o", markersize=9, color=BRAIN_COLOURS[brain], markeredgecolor="white", markeredgewidth=2)
        ax.text(s["ci_high"] + 25, y, f"{s['mean']:+.0f}", va="center", fontsize=9.5, color=TEXT)
    ax.axvline(0, color=TEXT_SECONDARY, linewidth=1)
    ax.set_yticks(range(len(order)), order, fontsize=10.5, color=TEXT)
    ax.set_xlabel("cash per week above or below the average of the same game", color=TEXT_SECONDARY)
    ax.grid(axis="x", color=GRID)
    style(ax, "The Hunter ends behind every other brain",
          "Vault minus game average, 150 games; dot = mean, line = 95% interval over 30 layouts")
    save(fig, "1_vault_vs_game.png")
    return {brain: values[brain] for brain in BRAIN_NAMES}


def map_size(stats: dict) -> dict:
    """One panel per map size, the same picture as chart 1 (small multiples: no crossing lines)."""
    by_size = stats["by_map_size"]
    sizes = [f"{size} km" for size in MAP_SIZES_KM]
    names = {"2.0 km": "2 km maps (crowded)", "2.5 km": "2.5 km maps", "3.0 km": "3 km maps (quiet)"}
    order = list(reversed(BRAIN_NAMES))
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.6), sharey=True, sharex=True)
    for ax, size in zip(axes, sizes):
        for y, brain in enumerate(order):
            s = by_size[size][brain]
            ax.plot([s["ci_low"], s["ci_high"]], [y, y], color=BRAIN_COLOURS[brain], linewidth=2,
                    solid_capstyle="round")
            ax.plot(s["mean"], y, "o", markersize=8, color=BRAIN_COLOURS[brain],
                    markeredgecolor="white", markeredgewidth=2)
        ax.axvline(0, color=TEXT_SECONDARY, linewidth=1)
        ax.grid(axis="x", color=GRID)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(GRID)
        ax.tick_params(colors=TEXT_SECONDARY, labelsize=9)
        ax.set_axisbelow(True)
        ax.set_title(f"{names[size]}\nFriedman p {by_size[size]['friedman_p']:.4f}", fontsize=10, color=TEXT)
    axes[0].set_yticks(range(len(order)), order, fontsize=10, color=TEXT)
    axes[1].set_xlabel("vault minus game average (dot = mean, line = 95% interval over 10 layouts)",
                       color=TEXT_SECONDARY)
    fig.suptitle("The bigger and quieter the map, the further the Hunter falls behind",
                 x=0.07, ha="left", fontsize=13, color=TEXT)
    fig.tight_layout()
    save(fig, "2_map_size.png")
    return {s: {brain: by_size[s][brain] for brain in BRAIN_NAMES} | {"friedman_p": by_size[s]["friedman_p"]}
            for s in sizes}


def label_positions(values: dict, gap: float) -> dict:
    """Label heights near the values, pushed apart so no two labels overlap."""
    positions = {}
    previous = None
    for name, value in sorted(values.items(), key=lambda item: item[1]):
        y = value if previous is None else max(value, previous + gap)
        positions[name] = previous = y
    return positions


def cash_by_day(rows: list[dict]) -> dict:
    """Vault at each day end minus the game's average at that moment, mean and 95% interval over layouts."""
    days = list(range(1, rules.DAYS_PER_WEEK + 1))
    game_day_mean = defaultdict(list)
    for row in rows:
        for day in days:
            game_day_mean[(row["layout"], row["rotation"], day)].append(row[f"vault_day{day}"])
    per_layout = defaultdict(list)            # (brain, day, layout) -> values over rotations
    for row in rows:
        for day in days:
            gap = row[f"vault_day{day}"] - statistics.mean(game_day_mean[(row["layout"], row["rotation"], day)])
            per_layout[(row["brain"], day, row["layout"])].append(gap)
    result = {}
    fig, ax = plt.subplots(figsize=(7, 4))
    for brain in BRAIN_NAMES:
        means, lows, highs = [], [], []
        for day in days:
            layout_values = [statistics.mean(v) for (b, d, _), v in per_layout.items() if b == brain and d == day]
            low, high = confidence_interval(layout_values)
            means.append(statistics.mean(layout_values))
            lows.append(low)
            highs.append(high)
        result[brain] = {"mean": means, "ci_low": lows, "ci_high": highs}
        ax.plot(days, means, "-o", color=BRAIN_COLOURS[brain], linewidth=2, markersize=7,
                markeredgecolor="white", markeredgewidth=1.5, label=brain)
    for brain, y in label_positions({brain: result[brain]["mean"][-1] for brain in BRAIN_NAMES}, gap=38).items():
        ax.text(days[-1] + 0.12, y, f"{brain} {result[brain]['mean'][-1]:+.0f}", va="center", fontsize=9.5, color=TEXT)
    ax.axhline(0, color=TEXT_SECONDARY, linewidth=1)
    ax.set_xticks(days, ["Mon", "Tue", "Wed", "Thu", "Fri"])
    ax.set_xlim(0.8, 6.1)
    ax.set_ylabel("vault minus game average at day end", color=TEXT_SECONDARY)
    ax.grid(axis="y", color=GRID)
    ax.legend(frameon=False, fontsize=9, ncols=5, loc="upper center", bbox_to_anchor=(0.5, -0.1))
    style(ax, "The Hunter's gap grows every day",
          "Vault minus game average at each day end, mean over 150 games (Friday intervals in chart 1)")
    save(fig, "3_cash_by_day.png")
    return result


def who_robs_whom(stats: dict) -> dict:
    loot = stats["who_robs_whom"]
    grid = [[loot[robber][robbed] for robbed in BRAIN_NAMES] for robber in BRAIN_NAMES]
    fig, ax = plt.subplots(figsize=(6.4, 4.4))
    image = ax.imshow(grid, cmap="Greys", vmin=0)
    top = max(max(row) for row in grid)
    for i, row in enumerate(grid):
        for j, value in enumerate(row):
            text = "" if i == j else f"{value:.0f}"
            ax.text(j, i, text, ha="center", va="center", fontsize=10,
                    color="white" if value > top * 0.55 else TEXT)
    ax.set_xticks(range(5), BRAIN_NAMES, fontsize=9.5, color=TEXT)
    ax.set_yticks(range(5), BRAIN_NAMES, fontsize=9.5, color=TEXT)
    ax.set_xlabel("robbed brain (its Ultima died)", color=TEXT_SECONDARY)
    ax.set_ylabel("robbing brain (its Ultima killed)", color=TEXT_SECONDARY)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.tick_params(length=0)
    colourbar = fig.colorbar(image, ax=ax, shrink=0.8)
    colourbar.set_label("loot per game", color=TEXT_SECONDARY)
    colourbar.outline.set_visible(False)
    ax.set_title("Only the Hunter and the Strategist take cash, from everyone", loc="left",
                 fontsize=12, color=TEXT, pad=22)
    ax.text(0, 1.03, "Loot per game, 150 games; row robs column", transform=ax.transAxes,
            fontsize=9.5, color=TEXT_SECONDARY)
    save(fig, "4_who_robs_whom.png")
    return loot


def thinking_time(stats: dict) -> dict:
    seconds = stats["summary"]["think_seconds"]
    order = sorted(BRAIN_NAMES, key=lambda brain: seconds[brain]["mean"])
    fig, ax = plt.subplots(figsize=(7, 3.4))
    for y, brain in enumerate(order):
        s = seconds[brain]
        ax.barh(y, s["mean"], height=0.55, color=BRAIN_COLOURS[brain])
        ax.text(s["mean"] + 0.4, y, f"{s['mean']:.1f} s (max {s['max']:.0f} s)", va="center", fontsize=9.5, color=TEXT)
    ax.set_yticks(range(len(order)), order, fontsize=10.5, color=TEXT)
    ax.set_xlabel("seconds of thinking per week (one bank)", color=TEXT_SECONDARY)
    ax.set_xlim(0, max(seconds[b]["mean"] for b in BRAIN_NAMES) * 1.45)
    ax.grid(axis="x", color=GRID)
    style(ax, "The Tactician's fight search is the most expensive thinking",
          "Mean over 150 games, measured while 4 games ran at once")
    save(fig, "5_thinking_time.png")
    return {brain: seconds[brain] for brain in BRAIN_NAMES}


def main() -> None:
    stats = json.loads(STATISTICS.read_text())
    rows = all_rows()
    add_derived(rows)
    FIGURES.mkdir(parents=True, exist_ok=True)
    dashboard = {
        "brains": list(BRAIN_NAMES), "colours": BRAIN_COLOURS,
        "vault_vs_game": vault_vs_game(stats), "map_size": map_size(stats), "cash_by_day": cash_by_day(rows),
        "who_robs_whom": who_robs_whom(stats), "thinking_seconds": thinking_time(stats),
        "vault": stats["vault"], "summary": stats["summary"],
    }
    DASHBOARD.parent.mkdir(parents=True, exist_ok=True)
    DASHBOARD.write_text(json.dumps(dashboard, indent=1))
    print(f"5 charts in {FIGURES}, dashboard numbers in {DASHBOARD}")


if __name__ == "__main__":
    main()
