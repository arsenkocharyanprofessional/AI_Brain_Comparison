"""The viewer's small web server. It uses only Python's standard library.

Run from the repository folder:  python -m app.server
then open http://localhost:8000 in a browser.

  /                     the viewer page and its files (app/static/)
  /api/replays          list of saved replay names, as JSON
  /api/replays/<name>   one replay, as JSON
  /api/roads/<size>     the streets of one map size (2000, 2500, 3000), as JSON

Replay files are stored gzip compressed, and browsers unpack gzip by
themselves, so a replay is sent exactly as it lies on disk.
"""

import argparse
import json
from functools import cache, partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from app.make_replay import REPLAYS_DIR
from engine.maps import MAP_SIZES_M, load_map
from engine.replay import lat_lon
from engine.vision import street_points

STATIC_DIR = Path(__file__).resolve().parent / "static"
REPLAY_SUFFIX = ".json.gz"
REPLAYS_API = "/api/replays"
ROADS_API = "/api/roads/"


def replay_names(replays_dir: Path) -> list[str]:
    """Names without the .json.gz ending, sorted."""
    if not replays_dir.is_dir():
        return []
    return sorted(path.name.removesuffix(REPLAY_SUFFIX) for path in replays_dir.glob("*" + REPLAY_SUFFIX))


@cache  # each map is read from disk only once while the server runs
def road_lines(size_m: int) -> list[list[list[float]]]:
    """Every street once, as a line of [lat, lon] points following its shape.

    The map stores each street twice (one per direction, see engine/maps.py),
    so only the direction going from the lower to the higher node id is kept.
    """
    graph = load_map(size_m)
    lines = []
    for start, end, key in graph.edges(keys=True):
        if start <= end:
            points = street_points(graph, (start, end, key))
            lines.append([lat_lon(x, y) for x, y in points])
    return lines


class ViewerHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, replays_dir: Path, **kwargs):
        self.replays_dir = replays_dir
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def do_GET(self):
        if self.path == REPLAYS_API:
            self.send_json(replay_names(self.replays_dir))
        elif self.path.startswith(REPLAYS_API + "/"):
            name = unquote(self.path.removeprefix(REPLAYS_API + "/"))
            self.send_replay(name)
        elif self.path.startswith(ROADS_API):
            self.send_roads(self.path.removeprefix(ROADS_API))
        else:
            super().do_GET()  # static files

    def send_json(self, data: list) -> None:
        body = json.dumps(data, separators=(",", ":")).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_replay(self, name: str) -> None:
        # Only names from the list are served, so a request like "../secret"
        # can never reach a file outside the replays folder.
        if name not in replay_names(self.replays_dir):
            self.send_error(404, "No such replay")
            return
        body = (self.replays_dir / (name + REPLAY_SUFFIX)).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_roads(self, size_text: str) -> None:
        if size_text not in [str(size) for size in MAP_SIZES_M]:
            self.send_error(404, "No such map size")
            return
        self.send_json(road_lines(int(size_text)))


def make_server(port: int, replays_dir: Path = REPLAYS_DIR) -> ThreadingHTTPServer:
    """Only reachable from this computer (localhost). port 0 picks a free port."""
    handler = partial(ViewerHandler, replays_dir=replays_dir)
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the Vault Wars replay viewer.")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    server = make_server(args.port)
    print(f"Viewer running at http://localhost:{args.port}  (press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
