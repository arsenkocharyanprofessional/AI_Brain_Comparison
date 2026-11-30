"""Play one game and save its replay for the viewer.

Run from the repository folder, for example:
  python -m app.make_replay --layout 1
  python -m app.make_replay --layout 12 --brains Planner Greedy Planner Planner Planner

--brains lists one brain per bank, in seat order (default: 5 Planners).
Replays go to data/replays/. They are not committed: the same command always
makes the identical file again.
"""

import argparse
from pathlib import Path

from brains.attacker import Attacker
from brains.convoy import Convoy
from brains.greedy import Greedy
from brains.hunter import Hunter
from brains.planner import Planner
from brains.strategist import Strategist
from brains.tactician import Tactician
from engine import rules
from engine.replay import Recorder
from engine.runner import play_game
from engine.state import create_state_from_file

BRAINS = {"Planner": Planner, "Greedy": Greedy, "Hunter": Hunter, "Tactician": Tactician, "Strategist": Strategist, "Convoy": Convoy, "Attacker": Attacker}  # Attacker: test brain only
LAYOUT_NUMBERS = range(1, 31)  # the 30 saved layouts in data/layouts
REPLAYS_DIR = Path(__file__).resolve().parent.parent / "data" / "replays"


def replay_file_name(layout: int, brain_names: list[str]) -> str:
    """For example layout_01_planner_greedy_planner_planner_planner.json.gz"""
    seats = "_".join(name.lower() for name in brain_names)
    return f"layout_{layout:02d}_{seats}.json.gz"


def make_replay(layout: int, brain_names: list[str], replays_dir: Path = REPLAYS_DIR) -> Path:
    state = create_state_from_file(layout)
    brains = [BRAINS[name]() for name in brain_names]
    recorder = Recorder(brain_names)
    play_game(state, brains, recorder)
    replays_dir.mkdir(parents=True, exist_ok=True)
    path = replays_dir / replay_file_name(layout, brain_names)
    recorder.save(state, path, replay_decisions(brains))
    return path


def replay_decisions(brains) -> list:
    """Every bank's decisions, oldest first, with only what the viewer shows."""
    entries = []
    for brain in brains:
        for decision in brain.decision_log():
            entries.append({"day": decision["day"], "tick": decision["tick"], "ultima": decision["ultima"],
                            "how": decision["how"], "text": decision["text"]})
    return sorted(entries, key=lambda entry: (entry["day"], entry["tick"]))


def main() -> None:
    parser = argparse.ArgumentParser(description="Play one game and save its replay.")
    parser.add_argument("--layout", type=int, required=True, choices=LAYOUT_NUMBERS,
                        metavar="1-30", help="layout number")
    parser.add_argument("--brains", nargs=rules.NUM_BANKS, choices=sorted(BRAINS),
                        default=["Planner"] * rules.NUM_BANKS, help="one brain per bank, in seat order")
    args = parser.parse_args()
    print(f"Playing layout {args.layout} with {', '.join(args.brains)} ...")
    path = make_replay(args.layout, args.brains)
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
