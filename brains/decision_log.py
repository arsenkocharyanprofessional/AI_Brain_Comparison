"""The decision log: what each Ultima decided and why, for the replay viewer (step 6.5).

The shared base writes an entry when an Ultima's everyday plan changes: a
new trip, driving home (and why), exploring, waiting, shopping, fleeing,
repairing, shooting back. Each brain adds its own decisions (attacks, fight
moves, meetings, rescues) in its own list. Something that lasts many ticks
(exploring, waiting, repairing) is written once, when it starts, so the log
stays readable.

Within a tick only an Ultima's last record counts: a brain built on the
Planner may change the Planner's order for an Ultima later in the same tick
(the Convoy's courier waits among its ATMs instead of at the vault), and
then its own reason replaces the Planner's.
"""


class DecisionLog:
    def __init__(self):
        self.entries = []           # {"day", "tick", "ultima", "how", "text"}, oldest first
        self.newest = {}            # Ultima id -> (how, about) of its newest entry
        self.this_tick = {}         # Ultima id -> ((how, about), entry): its last record this tick

    def record(self, view, ultima_id: str, how: str, reason: str, about=None) -> None:
        """Note "<Ultima> <how>: <reason>" for this tick (written by end_tick).

        about tells two entries with the same how apart (another trip, another enemy).
        """
        entry = {"day": view.day, "tick": view.tick, "ultima": ultima_id, "how": how,
                 "text": f"{ultima_id} {how}: {reason}"}
        self.this_tick[ultima_id] = ((how, about), entry)

    def end_tick(self) -> None:
        """Write each Ultima's last record of the tick, unless it repeats its newest entry."""
        for ultima_id, (key, entry) in self.this_tick.items():
            if self.newest.get(ultima_id) != key:
                self.newest[ultima_id] = key
                self.entries.append(entry)
        self.this_tick = {}

    def forget(self, ultima_id: str) -> None:
        """It died: whatever it does after the respawn is new."""
        self.newest.pop(ultima_id, None)
        self.this_tick.pop(ultima_id, None)

    def new_day(self) -> None:
        self.newest.clear()


def merged(*lists) -> list:
    """Several brains' decision lists as one, oldest first (same tick: the order given)."""
    entries = [entry for entries in lists for entry in entries]
    return sorted(entries, key=lambda entry: (entry["day"], entry["tick"]))
