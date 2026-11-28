"""The viewer's small web server. It uses only Python's standard library.

Run from the repository folder:  python -m app.server
then open http://localhost:8000 in a browser.

  /                     the viewer page and its files (app/static/)
  /api/replays          list of saved replay names, as JSON
  /api/replays/<name>   one replay, as JSON

Replay files are stored gzip compressed, and browsers unpack gzip by
themselves, so a replay is sent exactly as it lies on disk.
"""

import argparse
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from app.make_replay import REPLAYS_DIR

STATIC_DIR = Path(__file__).resolve().parent / "static"
REPLAY_SUFFIX = ".json.gz"
REPLAYS_API = "/api/replays"


def replay_names(replays_dir: Path) -> list[str]:
    """Names without the .json.gz ending, sorted."""
    if not replays_dir.is_dir():
        return []
    return sorted(path.name.removesuffix(REPLAY_SUFFIX) for path in replays_dir.glob("*" + REPLAY_SUFFIX))


class ViewerHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, replays_dir: Path, **kwargs):
        self.replays_dir = replays_dir
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def do_GET(self):
        if self.path == REPLAYS_API:
            self.send_json_list(replay_names(self.replays_dir))
        elif self.path.startswith(REPLAYS_API + "/"):
            name = unquote(self.path.removeprefix(REPLAYS_API + "/"))
            self.send_replay(name)
        else:
            super().do_GET()  # static files

    def send_json_list(self, names: list[str]) -> None:
        body = json.dumps(names).encode("utf-8")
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
