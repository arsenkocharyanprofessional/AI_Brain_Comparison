<p align="center">
  <img src="app/static/img/group.webp" alt="The five brains of Vault Wars" width="100%">
</p>

<h1 align="center">Vault Wars</h1>

<p align="center">
  <b>Five AI strategies race for cash on the real streets of Yerevan.</b><br>
  Each one runs a bank with four robots, and only one bank can end the week richest.
</p>

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="364 tests" src="https://img.shields.io/badge/tests-364-2ea44f">
  <img alt="150 games" src="https://img.shields.io/badge/experiment-150%20games-6f42c1">
  <img alt="Map data OpenStreetMap" src="https://img.shields.io/badge/map%20data-OpenStreetMap-7EBC6F?logo=openstreetmap&logoColor=white">
</p>

<p align="center">
  Group project for CS246/346 Artificial Intelligence, American University of Armenia.
</p>

---

## The idea

Five banks share the centre of Yerevan, downloaded from OpenStreetMap. Every bank owns eight ATMs hidden somewhere on the map and four robots called **Ultimas** that drive the real streets, empty the ATMs and bring the cash back to the vault. Ultimas can also shoot, rob each other and buy upgrades.

Each bank is controlled by a different **brain**. All five share the same base for collecting, and each one adds one method from the course that changes how it treats its rivals. The question is simple: **which way of thinking ends the week with the most cash?**

| | |
|---|---|
| **The map** | Real roads of central Yerevan, in 2, 2.5 and 3 km squares |
| **A game** | One week: Monday to Friday, 600 ticks a day |
| **Each bank** | 1 vault, 8 ATMs, 4 Ultimas, 1000 starting cash |
| **What a bank sees** | Only what its own Ultimas have seen (fog of war) |
| **The experiment** | 30 maps, each played 5 times so every brain sits in every vault once: 150 games |

## The five brains

<table>
  <tr>
    <td align="center" width="20%"><img src="app/static/img/robot-planner.webp" alt="Planner" width="140"><br><b>Planner</b></td>
    <td align="center" width="20%"><img src="app/static/img/robot-hunter.webp" alt="Hunter" width="140"><br><b>Hunter</b></td>
    <td align="center" width="20%"><img src="app/static/img/robot-strategist.webp" alt="Strategist" width="140"><br><b>Strategist</b></td>
    <td align="center" width="20%"><img src="app/static/img/robot-tactician.webp" alt="Tactician" width="140"><br><b>Tactician</b></td>
    <td align="center" width="20%"><img src="app/static/img/robot-convoy.webp" alt="Convoy" width="140"><br><b>Convoy</b></td>
  </tr>
  <tr>
    <td valign="top">Collects, explores and never starts a fight. The shared base of all five.</td>
    <td valign="top">One Ultima hunts full time. The other three collect.</td>
    <td valign="top">Learns who is weak, then strikes when the odds are good.</td>
    <td valign="top">Never looks for a fight, but plays the ones it gets.</td>
    <td valign="top">A courier moves cash, and teammates rescue each other.</td>
  </tr>
  <tr>
    <td valign="top"><sub>Constraint satisfaction, A* search, local search</sub></td>
    <td valign="top"><sub>A* interception and expected value</sub></td>
    <td valign="top"><sub>Game theory and Bayesian beliefs</sub></td>
    <td valign="top"><sub>Expectimax search with chance nodes</sub></td>
    <td valign="top"><sub>Multi robot coordination</sub></td>
  </tr>
</table>

**How the Planner thinks.** It splits the known ATMs between its free Ultimas with a constraint solver (most constrained Ultima first, forward checking, and branch and bound to keep the plan with the most expected cash). It orders each trip with nearest neighbour and then 2 opt, finds every route with A*, and learns how fast each ATM fills so it only visits ATMs worth the drive. Every other brain is the Planner plus one extra layer for dealing with rivals.

## The website

The project comes with its own local website: a story page, one page per brain, a replay viewer and a results dashboard.

<p align="center">
  <img src="docs/images/website-home.jpg" alt="Home page" width="100%">
</p>

**Replays.** Watch any game tick by tick on the real map: every Ultima, its health and cargo, each bank's cash over the week, and a plain English line for every decision a brain makes.

<p align="center">
  <img src="docs/images/website-replay.jpg" alt="Replay viewer" width="100%">
</p>

**Brain pages.** Each brain gets a page that explains, step by step and with a worked example, how it decides.

<p align="center">
  <img src="docs/images/website-brain.jpg" alt="Tactician brain page" width="100%">
</p>

## Results

Every number is an average over all 150 games, never a single game. Cash is measured against the average bank of the same game, so harder and easier maps compare fairly.

<p align="center">
  <img src="docs/images/website-results.jpg" alt="Cash a week compared with the average bank" width="100%">
</p>

| Brain | Vault on Friday | Vs. game average | Kills | Deaths | Thinking a week |
|---|---:|---:|---:|---:|---:|
| Tactician | 12,250 | +241 | 0.3 | 1.5 | 39.8 s |
| Planner | 12,124 | +115 | 0.3 | 2.0 | 2.5 s |
| Strategist | 12,101 | +92 | 2.4 | 2.1 | 2.9 s |
| Convoy | 12,034 | +25 | 0.3 | 1.9 | 4.6 s |
| Hunter | 11,535 | −474 | 5.3 | 1.0 | 8.6 s |

<sub>Kills and deaths are per game. Thinking time is for one bank, measured with 4 games running at once.</sub>

**What it means.**
* The **Hunter** ends behind every other brain, and the tests prove it (Friedman test, then Wilcoxon pairs with Holm correction, every p value 0.0012 or lower). It robs about 1,000 cash a game, but collects about 1,700 less than the others do.
* The other four **cannot be told apart**. The Tactician has the highest average, but its lead is small enough to be chance.
* **Map size matters.** On the small, crowded 2 km maps no brain is clearly better. On the larger maps the Hunter falls further behind.
* **Thinking costs.** The Tactician's fight search uses about 16 times the thinking time of the Planner, for a lead the tests cannot confirm.

<p align="center">
  <img src="docs/images/website-robs.jpg" alt="Who robs whom" width="100%">
</p>

## Run it yourself

You need Python 3.12. Clone the repository outside OneDrive and keep the virtual environment outside it too.

**Windows (PowerShell)**

```
py -3.12 -m venv C:\venvs\vault-wars
C:\venvs\vault-wars\Scripts\Activate.ps1
pip install -r requirements.txt
pytest
```

**macOS or Linux**

```
python3.12 -m venv ~/venvs/vault-wars
source ~/venvs/vault-wars/bin/activate
pip install -r requirements.txt
pytest
```

**Start the website.** From the repository folder, with the virtual environment active:

```
python -m app.make_replay --layout 1 --brains Tactician Planner Strategist Hunter Convoy
python -m app.server
```

Then open http://localhost:8000. The first command plays one game (about a minute) and saves its replay in `data/replays/`, where the Replays page finds it. Choose the brain of each seat with `--brains` and the map with `--layout` (1 to 30). Stop the server with Ctrl+C. The dark map background needs internet; everything else works offline.

**Run the whole experiment again** (about 40 minutes on 4 cores). The Results page reads `app/static/data/results.json`, which is already committed, so this is only needed to rebuild it from scratch:

```
python -m experiments.batch
python -m experiments.metrics
python -m experiments.results_stats
python -m experiments.charts
```

## What is where

| Folder | What it holds |
|---|---|
| `engine/` | The game itself: map, rules, one tick of the simulation, what each bank is allowed to see |
| `brains/` | One file per brain |
| `experiments/` | The 150 game batch, the statistics and the charts |
| `app/` | The website: replay viewer, brain pages and results dashboard |
| `data/` | The Yerevan road maps and the 30 game layouts (committed, so no download is needed) |
| `docs/` | The assignment, deliverables, report figures and the pictures on this page |
| `tests/` | The automated tests |

`CLAUDE.md` holds every game rule and design decision in full, and `STEPS.md` records how the project was built, stage by stage.

## Team

Arsen Kocharyan, Vahan Tonoyan, Mery Harutyunyan and Ani Sahakyan.

<sub>Map data © OpenStreetMap contributors. Brain artwork was generated for this project.</sub>
