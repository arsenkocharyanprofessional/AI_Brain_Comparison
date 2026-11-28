"""Step 4.1 check: the browser can fetch a replay as JSON from the server."""

import gzip
import json
import threading
import urllib.error
import urllib.request

import pytest

from app.make_replay import replay_file_name
from app.server import make_server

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


def test_serves_the_viewer_page(server_url):
    headers, body = fetch(server_url + "/")
    assert headers["Content-Type"].startswith("text/html")
    assert b"Vault Wars replay viewer" in body


def test_replay_file_name():
    name = replay_file_name(1, ["Planner", "Greedy", "Planner", "Planner", "Planner"])
    assert name == "layout_01_planner_greedy_planner_planner_planner.json.gz"
