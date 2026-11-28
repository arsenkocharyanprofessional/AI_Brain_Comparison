"""Gate A: the official check of the Planner before the viewer is built.

Plays all 30 layouts twice, once with 5 Planners and once with 5 Greedys
(no combat yet), and measures per map size what STEPS.md and CLAUDE.md ask
for: runtime, exploration by day 3, where the ATM cash goes, ATMs never
visited, how Ultimas spend their time, fill rate accuracy and thinking cost.
Then the paired comparison Planner vs Greedy (Wilcoxon signed rank).

Run from the repository folder:  python -m experiments.gate_a
Results go to experiments/output/gate_a.json and a summary is printed.
"""

import json
import os
import statistics
import time
from multiprocessing import Pool
from pathlib import Path

import networkx as nx
from scipy.stats import wilcoxon

from brains.greedy import Greedy
from brains.planner import Planner
from engine import rules
from engine.layout import layout_plan
from engine.movement import speed_with_cargo
from engine.runner import play_game
from engine.state import create_state_from_file
from engine.vision import known_share

BRAINS = {"Planner": Planner, "Greedy": Greedy}
OUTPUT = Path(__file__).resolve().parent / "output" / "gate_a.json"
TICKS_PER_WEEK = rules.DAYS_PER_WEEK * rules.TICKS_PER_DAY
FULL_EPSILON = 1e-9


def global_tick(state) -> int:
    return (state.day - 1) * rules.TICKS_PER_DAY + state.tick


def planner_mode(brain, ultima) -> str:
    stops = brain.trips.get(ultima.id)
    if stops:
        return "trip"
    if stops == []:
        return "home"
    if ultima.id in brain.explorer.routes:
        return "explore"
    return "wait"


class GateRecorder:
    """Watches the game after every tick (it sees the true state, brains do not)."""

    def __init__(self, brains):
        self.brains = brains
        self.found_at = {}            # ATM node -> global tick its bank first saw it
        self.wasted_unfound = 0.0     # fill lost at full ATMs the bank had not found
        self.wasted_found = 0.0       # fill lost at full ATMs the bank knew
        self.modes = {"trip": 0, "home": 0, "explore": 0, "wait": 0}
        self.day3 = None              # (map share known, own ATMs known) per bank

    def record(self, state):
        if state.day > rules.DAYS_PER_WEEK:
            return  # the frame after Friday: no more filling
        for bank, brain in zip(state.banks, self.brains):
            for atm in bank.atms:
                known = atm.node in bank.knowledge.atm_owner
                if known:
                    self.found_at.setdefault(atm.node, global_tick(state))
                if atm.cash >= rules.ATM_CAP - FULL_EPSILON:
                    # Next tick this ATM would have filled but cannot.
                    if known:
                        self.wasted_found += atm.fill_rate
                    else:
                        self.wasted_unfound += atm.fill_rate
            if isinstance(brain, Planner):
                for ultima in bank.ultimas:
                    self.modes[planner_mode(brain, ultima)] += 1
        if state.day == 4 and state.tick == 0:
            self.day3 = [day3_knowledge(state, bank) for bank in state.banks]


def day3_knowledge(state, bank) -> tuple:
    own_known = sum(1 for owner in bank.knowledge.atm_owner.values() if owner == bank.number)
    return known_share(state, bank), own_known


def dead_atms(state) -> int:
    """ATMs that can never be brought home in one day, even on the full map:
    vault to ATM empty, 1 tick to collect, back with 300 cash."""
    dead = 0
    for bank in state.banks:
        lengths = nx.single_source_dijkstra_path_length(state.graph, bank.vault.node, weight="length")
        for atm in bank.atms:
            meters = lengths[atm.node]   # every street is two way, so back is the same length
            ticks = meters / speed_with_cargo(0) + 1 + meters / speed_with_cargo(rules.ATM_CAP)
            dead += ticks > rules.TICKS_PER_DAY
    return dead


def fill_rate_errors(state, brains) -> tuple:
    """Mean error of the Friday estimate over found ATMs, and contradictions with the truth."""
    errors, contradictions = [], 0
    for bank, brain in zip(state.banks, brains):
        learner = getattr(brain, "learner", None)
        if learner is None:
            return None, None   # Greedy does not learn rates
        for atm in bank.atms:
            if atm.node not in learner.low:
                continue
            errors.append(abs(learner.rate(atm.node) - atm.fill_rate))
            inside = learner.low[atm.node] - 1e-6 <= atm.fill_rate <= learner.high[atm.node] + 1e-6
            contradictions += not inside
    return statistics.mean(errors), contradictions


def thinking_nodes(brain) -> int:
    nodes = brain.explorer.search_nodes + brain.driver.search_nodes
    if isinstance(brain, Planner):
        return nodes + brain.csp_nodes + brain.measure_nodes
    return nodes + brain.search_nodes


def play_one(job) -> dict:
    layout_number, size_m, brain_name = job
    state = create_state_from_file(layout_number)
    brains = [BRAINS[brain_name]() for _ in state.banks]
    recorder = GateRecorder(brains)
    started = time.perf_counter()
    play_game(state, brains, recorder)
    seconds = time.perf_counter() - started

    totals = {"collect": 0.0, "deliver": 0.0, "day_end_loss": 0.0}
    visited = set()
    for event in state.events:
        if event["type"] in totals:
            totals[event["type"]] += event["amount"]
        if event["type"] == "collect":
            visited.add(event["atm"])
    produced = sum(atm.fill_rate for bank in state.banks for atm in bank.atms) * TICKS_PER_WEEK
    left_in_atms = sum(atm.cash for bank in state.banks for atm in bank.atms)
    rate_error, contradictions = fill_rate_errors(state, brains)
    banks = len(state.banks)
    return {
        "layout": layout_number,
        "size_m": size_m,
        "brain": brain_name,
        "seconds": seconds,
        "produced": produced / banks,
        "delivered": totals["deliver"] / banks,
        "collected": totals["collect"] / banks,
        "day_end_loss": totals["day_end_loss"] / banks,
        "left_in_atms": left_in_atms / banks,
        "wasted_unfound": recorder.wasted_unfound / banks,
        "wasted_found": recorder.wasted_found / banks,
        "vault_cash": [bank.vault.cash for bank in state.banks],
        "known_share_day3": statistics.mean(share for share, _ in recorder.day3),
        "own_atms_day3": statistics.mean(atms for _, atms in recorder.day3),
        "own_atms_friday": statistics.mean(
            sum(1 for owner in bank.knowledge.atm_owner.values() if owner == bank.number) for bank in state.banks),
        "atms_never_visited": sum(1 for atm in state.atms_by_node if atm not in visited) / banks,
        "dead_atms": dead_atms(state),
        "modes": recorder.modes,
        "rate_error_friday": rate_error,
        "rate_contradictions": contradictions,
        "thinking_nodes": statistics.mean(thinking_nodes(brain) for brain in brains),
    }


# Summary

def mean_of(rows, key) -> float:
    return statistics.mean(row[key] for row in rows)


def print_size_table(results) -> None:
    for brain_name in BRAINS:
        print(f"\n{brain_name}, means per bank (per game for seconds)")
        for size_m in sorted({row["size_m"] for row in results}):
            rows = [r for r in results if r["brain"] == brain_name and r["size_m"] == size_m]
            produced = mean_of(rows, "produced")
            shares = {key: 100 * mean_of(rows, key) / produced
                      for key in ("delivered", "left_in_atms", "wasted_unfound", "wasted_found")}
            print(f"  {size_m / 1000} km: seconds {mean_of(rows, 'seconds'):.1f} (max {max(r['seconds'] for r in rows):.1f}),"
                  f" produced {produced:.0f}, delivered {mean_of(rows, 'delivered'):.0f},"
                  f" lost at day end {mean_of(rows, 'day_end_loss'):.1f}")
            print("    shares of produced: " + ", ".join(f"{k} {v:.0f}%" for k, v in shares.items()))
            print(f"    day 3: map known {100 * mean_of(rows, 'known_share_day3'):.0f}%,"
                  f" own ATMs {mean_of(rows, 'own_atms_day3'):.1f}; Friday own ATMs {mean_of(rows, 'own_atms_friday'):.1f};"
                  f" never visited {mean_of(rows, 'atms_never_visited'):.1f} of 8; dead ATMs {sum(r['dead_atms'] for r in rows)}")
            if brain_name == "Planner":
                modes = {mode: sum(r["modes"][mode] for r in rows) for mode in rows[0]["modes"]}
                total = sum(modes.values())
                print("    Ultima time: " + ", ".join(f"{m} {100 * n / total:.0f}%" for m, n in modes.items()))
                print(f"    fill rate error Friday {mean_of(rows, 'rate_error_friday'):.3f},"
                      f" contradictions {sum(r['rate_contradictions'] for r in rows)}")
            print(f"    thinking nodes per bank {mean_of(rows, 'thinking_nodes'):.0f}")


def print_comparison(results) -> None:
    by_layout = {}
    for row in results:
        by_layout.setdefault(row["layout"], {})[row["brain"]] = row["delivered"]
    layouts = sorted(by_layout)
    planner = [by_layout[n]["Planner"] for n in layouts]
    greedy = [by_layout[n]["Greedy"] for n in layouts]
    ratios = [p / g for p, g in zip(planner, greedy)]
    wins = sum(p > g for p, g in zip(planner, greedy))
    test = wilcoxon(planner, greedy)
    print(f"\nPlanner vs Greedy, delivered per bank on {len(layouts)} paired layouts:")
    print(f"  means {statistics.mean(planner):.0f} vs {statistics.mean(greedy):.0f}, Planner wins {wins},"
          f" ratio mean {statistics.mean(ratios):.2f} (min {min(ratios):.2f}, max {max(ratios):.2f}),"
          f" Wilcoxon p = {test.pvalue:.2g}")


def main() -> None:
    jobs = [(number, size_m, brain_name) for brain_name in BRAINS for number, size_m in layout_plan()]
    with Pool(os.cpu_count()) as pool:
        results = pool.map(play_one, jobs)
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps(results, indent=1))
    print_size_table(results)
    print_comparison(results)


if __name__ == "__main__":
    main()
