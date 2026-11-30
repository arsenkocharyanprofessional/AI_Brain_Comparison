# Vault Wars

CS246/346 Artificial Intelligence group project at AUA. Five AI brains run rival banks on the real road network of central Yerevan, and we compare how they do.

See `CLAUDE.md` for the rules and decisions, and `STEPS.md` for build progress.

## Setup

You need Python 3.12. Clone the repo outside OneDrive (we use `C:\dev\vault-wars`) and create the virtual environment outside OneDrive too, for example in `C:\venvs\vault-wars` on Windows.

Windows (PowerShell):

```
py -3.12 -m venv C:\venvs\vault-wars
C:\venvs\vault-wars\Scripts\Activate.ps1
pip install -r requirements.txt
pytest
```

macOS or Linux:

```
python3.12 -m venv ~/venvs/vault-wars
source ~/venvs/vault-wars/bin/activate
pip install -r requirements.txt
pytest
```

## Website (replays, brains and results)

From the repository folder, with the virtual environment active:

```
python -m app.make_replay --layout 1 --brains Tactician Planner Strategist Hunter Convoy
python -m app.server
```

Then open http://localhost:8000 in a browser. The site has five pages: Home, Brains (one page per brain), Replays, Results and Method. The first command plays one game (about a minute) and saves its replay in `data/replays/`, where the Replays page finds it. Choose the brain of each seat with `--brains`. Stop the server with Ctrl+C.

The Results page reads `app/static/data/results.json`, which is committed. To make it again from scratch (about 40 minutes on 4 cores):

```
python -m experiments.batch
python -m experiments.metrics
python -m experiments.results_stats
python -m experiments.charts
```

The dark map background on the Replays page needs internet; everything else works offline.

## Folders

* `engine/` game rules and simulation
* `brains/` one file per brain
* `experiments/` batch runner and statistics
* `app/` the website: replay viewer, brain pages and results
* `data/` cached maps and layouts (committed)
* `docs/` assignment and deliverables
* `tests/` unit tests

Map data from OpenStreetMap contributors.
