"""Steps 4.1 and 4.2: the server sends replays and roads, and they line up."""

import gzip
import json
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from app.make_replay import replay_file_name
from app.server import make_server, road_lines
from engine.maps import MAP_SIZES_M, load_map
from engine.replay import game_meta
from engine.state import create_state_from_file

FAKE_REPLAY = {"meta": {"brains": ["Planner"] * 5}, "frames": [{"vault_cash": [1000] * 5}], "events": []}


@pytest.fixture
def server_url(tmp_path):
    with gzip.open(tmp_path / "layout_01_test.json.gz", "wt", encoding="utf-8") as file:
        json.dump(FAKE_REPLAY, file)
    (tmp_path / "notes.txt").write_text("not a replay")
    server = make_server(0, replays_dir=tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def fetch(url):
    with urllib.request.urlopen(url) as response:
        return response.headers, response.read()


def test_lists_only_replay_files(server_url):
    _, body = fetch(server_url + "/api/replays")
    assert json.loads(body) == ["layout_01_test"]


def test_sends_a_replay_as_gzip_json(server_url):
    headers, body = fetch(server_url + "/api/replays/layout_01_test")
    assert headers["Content-Type"] == "application/json"
    assert headers["Content-Encoding"] == "gzip"  # the browser unpacks it by itself
    assert json.loads(gzip.decompress(body)) == FAKE_REPLAY


@pytest.mark.parametrize("name", ["missing", "notes.txt", "..%2F..%2Fengine%2Frules.py", "../layout_01_test"])
def test_unknown_or_outside_names_are_refused(server_url, name):
    with pytest.raises(urllib.error.HTTPError) as error:
        fetch(server_url + "/api/replays/" + name)
    assert error.value.code == 404


def test_serves_the_home_page_and_the_viewer(server_url):
    headers, body = fetch(server_url + "/")
    assert headers["Content-Type"].startswith("text/html")
    assert b"<title>Vault Wars</title>" in body
    _, viewer = fetch(server_url + "/replay.html")
    assert b'id="replay-picker"' in viewer


SITE_PAGES = ["index.html", "brains.html", "brain.html", "replay.html", "results.html", "method.html"]


def local_files(text: str) -> set[str]:
    """Files a page or script points to inside the site (no web addresses, no anchors)."""
    found = set(re.findall(r'(?:src|href)="([^"#?:]+)"', text))
    found |= set(re.findall(r'"((?:img|data|vendor)/[^"]+\.(?:webp|json|js|css))"', text))
    # Paths built in a script from pieces ("img/face-" + name) are left out; plain ones only.
    return {path for path in found if re.fullmatch(r"[\w./-]+", path)}


def test_every_file_the_site_points_to_exists(server_url):
    """Each page, and everything its HTML and scripts load, is served (a broken picture would fail here)."""
    checked = set()
    to_check = list(SITE_PAGES)
    while to_check:
        path = to_check.pop()
        if path in checked:
            continue
        checked.add(path)
        _, body = fetch(server_url + "/" + path)   # raises on a 404
        if path.endswith((".html", ".js")):
            to_check.extend(local_files(body.decode("utf-8")) - checked)
    for brain in ("planner", "hunter", "tactician", "strategist", "convoy"):   # built in script from the name
        fetch(server_url + "/img/face-" + brain + ".webp")
    assert "data/results.json" in checked


def test_results_file_has_every_brain():
    results = json.loads((Path(__file__).resolve().parent.parent / "app" / "static" / "data" / "results.json").read_text())
    brains = {"Planner", "Hunter", "Tactician", "Strategist", "Convoy"}
    for part in ("vault_vs_game", "who_robs_whom", "thinking_seconds", "cash_by_day"):
        assert set(results[part]) == brains
    for size in results["map_size"].values():
        assert brains <= set(size)


def test_replay_file_name():
    name = replay_file_name(1, ["Planner", "Greedy", "Planner", "Planner", "Planner"])
    assert name == "layout_01_planner_greedy_planner_planner_planner.json.gz"


def test_sends_each_street_once(server_url):
    _, body = fetch(server_url + "/api/roads/2000")
    lines = json.loads(body)
    graph = load_map(2000)
    assert len(lines) == graph.number_of_edges() // 2  # every street is stored once per direction
    assert all(len(line) >= 2 for line in lines)


@pytest.mark.parametrize("size", ["1000", "abc", "2000/../2500"])
def test_unknown_map_sizes_are_refused(server_url, size):
    with pytest.raises(urllib.error.HTTPError) as error:
        fetch(server_url + "/api/roads/" + size)
    assert error.value.code == 404


@pytest.mark.parametrize("size_m", MAP_SIZES_M)
def test_every_vault_atm_and_shop_sits_on_a_drawn_road(size_m):
    """What the viewer draws must line up: places are road ends, in the same units."""
    road_ends = {tuple(point) for line in road_lines(size_m) for point in (line[0], line[-1])}
    layout_number = {2000: 1, 2500: 11, 3000: 21}[size_m]
    meta = game_meta(create_state_from_file(layout_number), ["Planner"] * 5)
    assert meta["size_m"] == size_m
    places = meta["vaults"] + meta["shops"] + [atm["pos"] for atm in meta["atms"]]
    assert len(places) == 5 + 2 + 40
    assert all(tuple(place) in road_ends for place in places)
