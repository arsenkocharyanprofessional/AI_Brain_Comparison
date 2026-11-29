"""Replay files: everything the viewer needs to play a game back.

A replay holds:
  meta    the layout: map size, safe zone radius, vault, ATM and shop
          positions, Ultima ids, and the brain playing each bank
  frames  one snapshot after every tick (frame 0 is the start of the game):
          every vault's cash, and for every Ultima its position, HP, ammo,
          cargo, ammo capacity and cargo capacity (these two grow with shop
          upgrades). HP 0 means dead: it stays at the spot where it died
          until it respawns.
  events  the full event log
  decisions  what the brains decided and why (brains/decision_log.py),
          oldest first: day, tick, Ultima, how (a short label) and text

Positions are stored as latitude and longitude (6 decimals, about 0.1 m) so
the map in the browser can use them directly. Files are gzip compressed JSON.
"""

import gzip
import io
import json
from pathlib import Path

from engine.geometry import node_xy, to_lonlat
from engine.layout import SAFE_ZONE_RADIUS_M
from engine.state import GameState
from engine.vision import ultima_xy


def lat_lon(x: float, y: float) -> list[float]:
    lon, lat = to_lonlat(x, y)
    return [round(lat, 6), round(lon, 6)]


def node_lat_lon(state: GameState, node: int) -> list[float]:
    return lat_lon(*node_xy(state.graph, node))


def game_meta(state: GameState, brain_names: list[str]) -> dict:
    return {
        "brains": brain_names,
        "layout_seed": state.layout.seed,
        "size_m": state.layout.size_m,
        "safe_zone_m": SAFE_ZONE_RADIUS_M,
        "vaults": [node_lat_lon(state, bank.vault.node) for bank in state.banks],
        "atms": [{"bank": atm.bank, "pos": node_lat_lon(state, atm.node)}
                 for bank in state.banks for atm in bank.atms],
        "shops": [node_lat_lon(state, shop.node) for shop in state.shops],
        "ultimas": [ultima.id for bank in state.banks for ultima in bank.ultimas],
    }


def frame(state: GameState) -> dict:
    """One snapshot. Ultimas are listed in the same order as meta["ultimas"]."""
    ultimas = []
    for bank in state.banks:
        for ultima in bank.ultimas:
            ultimas.append(lat_lon(*ultima_xy(state.graph, ultima))
                           + [ultima.hp, ultima.ammo, round(ultima.cargo, 1),
                              ultima.max_ammo, ultima.cargo_capacity])
    return {
        "vault_cash": [round(bank.vault.cash, 1) for bank in state.banks],
        "ultimas": ultimas,
    }


class Recorder:
    """Collects a frame after every tick; save() writes the replay file.

    brain_names[n] is the brain playing bank n, so the viewer can label banks.
    """

    def __init__(self, brain_names: list[str] | None = None):
        self.brain_names = brain_names
        self.frames: list[dict] = []
        self.meta: dict | None = None

    def record(self, state: GameState) -> None:
        if self.meta is None:
            names = self.brain_names or ["Script"] * len(state.banks)
            self.meta = game_meta(state, names)
        self.frames.append(frame(state))

    def save(self, state: GameState, path: Path, decisions: list = ()) -> None:
        replay = {"meta": self.meta, "frames": self.frames, "events": state.events,
                  "decisions": list(decisions)}
        # No time stamp or file name inside the file, so the same game always
        # gives a byte for byte identical file.
        with open(path, "wb") as out:
            with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, filename="") as raw:
                with io.TextIOWrapper(raw, encoding="utf-8") as file:
                    json.dump(replay, file, separators=(",", ":"))


def load_replay(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as file:
        return json.load(file)
