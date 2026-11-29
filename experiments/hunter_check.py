"""Hunter part 4: how the Hunter does against 4 Planners (45 weeks).

Weeks: layouts 1 to 3, 11 to 13 and 21 to 23 (3 per map size, the same as
Gate B), the Hunter in each of the 5 seats against 4 Planners. Also the same
9 layouts with 5 Planners, to compare each seat with a Planner in that seat.

Variants of the Hunter (to measure what its upgrades are worth):
  normal      the Hunter as built (buys with its table)
  no_buy      the hunter buys nothing (collectors still buy as Planners)
  free_fp     like no_buy, but the hunter has firepower tier 1 from Monday
  free_ammo   like no_buy, but the hunter has ammo tier 1 from Monday

Run from the repository folder:  python -m experiments.hunter_check
Results go to experiments/output/hunter_check.json and a summary is printed.
"""

import json
import statistics
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

from brains.hunter import Hunter
from brains.planner import Planner
from engine import rules
from engine.runner import play_game
from engine.state import create_state_from_file

LAYOUTS = (1, 2, 3, 11, 12, 13, 21, 22, 23)
MAP_SIZE = {1: "2 km", 2: "2 km", 3: "2 km", 11: "2.5 km", 12: "2.5 km", 13: "2.5 km",
            21: "3 km", 22: "3 km", 23: "3 km"}
VARIANTS = ("normal", "no_buy", "free_fp", "free_ammo")
OUTPUT = Path(__file__).resolve().parent / "output" / "hunter_check.json"
TICKS_PER_WEEK = rules.DAYS_PER_WEEK * rules.TICKS_PER_DAY
FIGHT_GAP_TICKS = 20


def week_tick(event) -> int:
    return (event["day"] - 1) * rules.TICKS_PER_DAY + event["tick"]


def bank_of(ultima_id) -> int:
    return int(ultima_id[1:ultima_id.index("-")])


def make_hunter(variant, state, seat) -> Hunter:
    hunter = Hunter()
    if variant != "normal":
        hunter.hunter_shopper.value_per_tick = {}       # the hunter buys nothing
    hunter_ultima = state.banks[seat].ultimas[-1]
    if variant == "free_fp":
        hunter_ultima.upgrades["firepower"] = 1
    if variant == "free_ammo":
        hunter_ultima.upgrades["ammo"] = 1
        hunter_ultima.ammo = hunter_ultima.max_ammo
    return hunter


def fight_outcome(events, attacker, target, start) -> str:
    """How the fight that started with our shot at `start` ended: won, lost or no kill.

    The fight goes on while the two shoot at each other with gaps of at most
    FIGHT_GAP_TICKS (the fight definition in CLAUDE.md).
    """
    last_shot = start
    for event in events:
        tick = week_tick(event)
        if tick < start:
            continue
        if tick > last_shot + FIGHT_GAP_TICKS:
            break
        if event["type"] == "shot" and {event["shooter"], event["target"]} == {attacker, target}:
            last_shot = tick
        if event["type"] == "death" and event["victim"] == target and event["killer"] == attacker:
            return "won"
        if event["type"] == "death" and event["victim"] == attacker:
            return "lost"
        if event["type"] == "death" and event["victim"] == target:
            return "no kill"        # someone else killed it
    return "no kill"


def engagements(hunter: Hunter, events) -> list:
    """Every fight our side started, with its predicted win chance and what really happened."""
    found = []
    for decision in hunter.decisions:
        if decision["how"] not in ("attacks", "takes a chance on"):
            continue
        start = (decision["day"] - 1) * rules.TICKS_PER_DAY + decision["tick"]
        outcome = fight_outcome(events, decision["ultima"], decision["target"], start)
        found.append({"who": "hunter" if decision["how"] == "attacks" else "collector",
                      "win_chance": decision["win_chance"], "outcome": outcome})
    return found


def bank_stats(state, seat) -> dict:
    prefix = f"B{seat}-"
    hunter_id = state.banks[seat].ultimas[-1].id
    events = state.events
    deaths = [e for e in events if e["type"] == "death"]
    return {
        "vault": state.banks[seat].vault.cash,
        "collected": sum(e["amount"] for e in events if e["type"] == "collect" and e["ultima"].startswith(prefix)),
        "loot_hunter": sum(e["loot"] for e in deaths if e["killer"] == hunter_id),
        "loot_collectors": sum(e["loot"] for e in deaths
                               if e["killer"] and e["killer"].startswith(prefix) and e["killer"] != hunter_id),
        "kills_hunter": sum(1 for e in deaths if e["killer"] == hunter_id),
        "kills_collectors": sum(1 for e in deaths
                                if e["killer"] and e["killer"].startswith(prefix) and e["killer"] != hunter_id),
        "deaths_hunter": sum(1 for e in deaths if e["victim"] == hunter_id),
        "deaths_collectors": sum(1 for e in deaths if e["victim"].startswith(prefix) and e["victim"] != hunter_id),
        "cash_lost_in_deaths": sum(e["loot"] + e["lost"] for e in deaths if e["victim"].startswith(prefix)),
        "day_end_loss": sum(e["amount"] for e in events if e["type"] == "day_end_loss" and e["ultima"].startswith(prefix)),
        "spent_in_shops": sum(e["price"] for e in events if e["type"] == "buy" and e["ultima"].startswith(prefix)),
        "ammo_spent": sum(e["cost"] for e in events if e["type"] == "ammo_bought" and e["ultima"].startswith(prefix)),
        "hunter_buys": [e["upgrade"] for e in events if e["type"] == "buy" and e["ultima"] == hunter_id],
    }


def play_week(job) -> dict:
    layout, seat, variant = job
    state = create_state_from_file(layout)
    if seat is None:
        brains = [Planner() for _ in range(rules.NUM_BANKS)]
    else:
        brains = [Planner() for _ in range(rules.NUM_BANKS)]
        brains[seat] = make_hunter(variant, state, seat)
    started = time.time()
    play_game(state, brains)
    result = {"layout": layout, "seat": seat, "variant": variant, "seconds": time.time() - started,
              "vaults": [bank.vault.cash for bank in state.banks],
              "collected": [sum(e["amount"] for e in state.events
                                if e["type"] == "collect" and bank_of(e["ultima"]) == bank.number)
                            for bank in state.banks],
              "deaths_all": sum(1 for e in state.events if e["type"] == "death"),
              "cash_hit_all": sum(e["loot"] + e["lost"] for e in state.events if e["type"] == "death")}
    if seat is not None:
        hunter = brains[seat]
        result["bank"] = bank_stats(state, seat)
        result["engagements"] = engagements(hunter, state.events)
        result["hunter_time"] = dict(hunter.hunter_time)
        result["hunt_nodes"] = hunter.hunt_nodes
        result["decision_kinds"] = dict(Counter(d["how"] for d in hunter.decisions))
    return result


def all_jobs() -> list:
    jobs = [(layout, None, "planners") for layout in LAYOUTS]
    for variant in VARIANTS:
        jobs += [(layout, seat, variant) for layout in LAYOUTS for seat in range(rules.NUM_BANKS)]
    return jobs


def mean_and_error(values) -> tuple[float, float]:
    """Mean, and its measuring error (standard error of the mean)."""
    if len(values) < 2:
        return statistics.mean(values), 0.0
    return statistics.mean(values), statistics.stdev(values) / len(values) ** 0.5


def by_size(rows, value):
    """{map size: values} plus "all"."""
    groups = {"all": [value(row) for row in rows]}
    for size in ("2 km", "2.5 km", "3 km"):
        groups[size] = [value(row) for row in rows if MAP_SIZE[row["layout"]] == size]
    return groups


def show(label, rows, value):
    parts = []
    for size, values in by_size(rows, value).items():
        mean, error = mean_and_error(values)
        parts.append(f"{size} {mean:+.0f} (error {error:.0f})")
    print(f"  {label}: " + ", ".join(parts))


def summarize(results):
    planners = {row["layout"]: row for row in results if row["variant"] == "planners"}
    hunters = [row for row in results if row["variant"] == "normal"]
    variant_rows = {v: {(r["layout"], r["seat"]): r for r in results if r["variant"] == v} for v in VARIANTS}

    def others_mean(row):
        return statistics.mean(v for bank, v in enumerate(row["vaults"]) if bank != row["seat"])

    def same_seat_planner(row):
        return planners[row["layout"]]["vaults"][row["seat"]]

    print("\nVault cash, Hunter as built (45 weeks), mean per week with measuring error:")
    show("Hunter minus the 4 Planners of the same week", hunters, lambda r: r["vaults"][r["seat"]] - others_mean(r))
    show("Hunter minus a Planner in the same seat (5 Planner week)", hunters,
         lambda r: r["vaults"][r["seat"]] - same_seat_planner(r))
    show("The 4 Planners with a Hunter minus the same seats with no Hunter", hunters,
         lambda r: others_mean(r) - statistics.mean(v for b, v in enumerate(planners[r["layout"]]["vaults"]) if b != r["seat"]))
    ahead = sum(1 for r in hunters if r["vaults"][r["seat"]] > others_mean(r))
    print(f"  Hunter ahead of the 4 Planners' average in {ahead} of {len(hunters)} weeks")
    show("Hunter bank collected minus a Planner in the same seat", hunters,
         lambda r: r["collected"][r["seat"]] - planners[r["layout"]]["collected"][r["seat"]])

    print("\nHunter bank per week (as built):")
    for key in ("loot_hunter", "loot_collectors", "kills_hunter", "kills_collectors", "deaths_hunter",
                "deaths_collectors", "cash_lost_in_deaths", "day_end_loss", "spent_in_shops", "ammo_spent"):
        show(key, hunters, lambda r, key=key: r["bank"][key])
    show("deaths in the whole week (all banks)", hunters, lambda r: r["deaths_all"])
    show("cash stolen or destroyed in the whole week", hunters, lambda r: r["cash_hit_all"])
    show("same two, 5 Planner weeks: deaths", list(planners.values()), lambda r: r["deaths_all"])
    buys = Counter(u for r in hunters for u in r["bank"]["hunter_buys"])
    print(f"  hunter purchases in 45 weeks: {dict(buys)}")

    print("\nFights our side started (as built): predicted win chance against what happened")
    for who in ("hunter", "collector"):
        fights = [e for r in hunters for e in r["engagements"] if e["who"] == who]
        if not fights:
            continue
        outcomes = Counter(e["outcome"] for e in fights)
        predicted = statistics.mean(e["win_chance"] for e in fights)
        print(f"  {who}: {len(fights)} fights ({len(fights) / len(hunters):.1f} per week), predicted win "
              f"{predicted:.0%}, really won {outcomes['won'] / len(fights):.0%}, lost "
              f"{outcomes['lost'] / len(fights):.0%}, no kill {outcomes['no kill'] / len(fights):.0%}")
        for low, high in ((0.0, 0.6), (0.6, 0.8), (0.8, 0.95), (0.95, 1.01)):
            group = [e for e in fights if low <= e["win_chance"] < high]
            if group:
                won = sum(e["outcome"] == "won" for e in group) / len(group)
                print(f"    predicted {low:.0%} to {min(high, 1):.0%}: {len(group)} fights, really won {won:.0%}")

    print("\nHunter time (share of the week's 3000 ticks):")
    totals = Counter()
    for r in hunters:
        totals.update(r["hunter_time"])
    week_ticks = TICKS_PER_WEEK * len(hunters)
    for job, ticks in totals.most_common():
        print(f"  {job}: {ticks / week_ticks:.0%}")
    print(f"  fight rule, dead or repairing (the rest): {1 - sum(totals.values()) / week_ticks:.0%}")
    kinds = Counter()
    for r in hunters:
        kinds.update(r["decision_kinds"])
    print(f"  decisions per week: " + ", ".join(f"{k} {v / len(hunters):.1f}" for k, v in kinds.items()))

    print("\nWhat the hunter's upgrades are worth (paired with no_buy, same layout and seat):")
    for variant in ("free_fp", "free_ammo", "normal"):
        rows = [(variant_rows[variant][key], variant_rows["no_buy"][key]) for key in variant_rows["no_buy"]]
        diffs = [a["vaults"][a["seat"]] - b["vaults"][b["seat"]] for a, b in rows]
        mean, error = mean_and_error(diffs)
        loot = statistics.mean(a["bank"]["loot_hunter"] - b["bank"]["loot_hunter"] for a, b in rows)
        print(f"  {variant} minus no_buy: vault {mean:+.0f} (error {error:.0f}), hunter loot {loot:+.0f}")

    seconds = [r["seconds"] for r in hunters]
    nodes = [r["hunt_nodes"] for r in hunters]
    print(f"\nRuntime per week {statistics.mean(seconds):.1f} s; hunter search nodes per week {statistics.mean(nodes):.0f}")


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
