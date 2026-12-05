"""Strategist: what it believes about each rival bank (Bayesian updating, the game rules, Strategist).

Two rates per rival bank, each learned from counts with an even start
(a Beta(1, 1) prior, so its estimate begins at 50 percent):

* Aggression: when one of its Ultimas meets one of ours, how often it
  shoots first. A meeting is an (own Ultima, rival Ultima) pair in line of
  fire; it ends after MEETING_GAP_TICKS without line of fire between them.
  It counts as "attacked" if the rival shoots at us before we shoot at it,
  "peaceful" if it ends without the rival shooting first. Meetings where we
  shoot first say nothing about the rival (every brain shoots back), so
  they are not counted.
* Strength: of the fights between us that ended in a death, how often the
  dead one was ours. This picks up what the view does not show, such as
  firepower upgrades.

Estimate = (1 + times it happened) / (2 + times it could have happened),
the mean of the Beta posterior.

What the view shows and what we infer:
* Our own deaths: an own Ultima newly dead; the killer is the rival that
  shot at it in its last tick (shot_by).
* Rival deaths: a rival that one of ours shot at last tick, gone from view
  this tick while our shooter is still alive. Dead Ultimas are off the map.
  A living rival could leave our 150 m vision in one tick only if it was
  further than 150 m minus both top speeds (the rival's guessed at the
  fastest upgrade, 44 m); a rival that vanishes from further away than
  that is not counted (with the 75 m range: shots from 71 to 75 m).
  shortcut: if a third bank landed the killing hit, we still count the
  kill as ours.
"""

from collections import Counter
from dataclasses import dataclass

from brains.fill_rates import global_tick
from engine import rules
from engine.geometry import distance

MEETING_GAP_TICKS = 20        # the same gap as the fight definition (the game rules, Experiments)


def bank_of(ultima_id: str) -> int:
    return int(ultima_id[1:ultima_id.index("-")])


def beta_mean(happened: int, did_not: int) -> float:
    return (1 + happened) / (2 + happened + did_not)


@dataclass
class Meeting:
    last_in_line: int             # week tick it was last in line of fire
    decided: bool = False         # someone shot already


class RivalBeliefs:
    def __init__(self):
        self.counts = {}              # rival bank -> Counter: attacked, peaceful, their_kills, our_kills
        self.meetings = {}            # (own id, rival id) -> Meeting
        self.alive_last_tick = set()  # own Ultima ids
        self.seen_last_tick = {}      # rival id -> its sighting
        self.own_last_tick = {}       # own Ultima id -> its state last tick

    def count(self, bank: int, what: str) -> None:
        self.counts.setdefault(bank, Counter())[what] += 1

    def aggression(self, bank: int) -> float:
        counts = self.counts.get(bank, Counter())
        return beta_mean(counts["attacked"], counts["peaceful"])

    def strength(self, bank: int) -> float:
        counts = self.counts.get(bank, Counter())
        return beta_mean(counts["their_kills"], counts["our_kills"])

    def summary(self, bank: int) -> str:
        counts = self.counts.get(bank, Counter())
        return (f"bank {bank}: aggression {self.aggression(bank):.0%} "
                f"(attacked us {counts['attacked']} of {counts['attacked'] + counts['peaceful']} meetings), "
                f"strength {self.strength(bank):.0%} "
                f"(killed {counts['their_kills']} of ours, lost {counts['our_kills']})")

    # Each tick, before deciding

    def observe(self, view, our_shots_last_tick: dict) -> None:
        """our_shots_last_tick: own Ultima id -> rival id it shot at last tick."""
        now = global_tick(view)
        self.update_meetings(view, now, our_shots_last_tick)
        self.update_deaths(view, our_shots_last_tick)
        self.alive_last_tick = {u.id for u in view.ultimas if u.respawn_left == 0}
        self.seen_last_tick = {enemy.id: enemy for enemy in view.enemies}
        self.own_last_tick = {u.id: u for u in view.ultimas}

    def meeting(self, own_id, rival_id, now) -> Meeting:
        return self.meetings.setdefault((own_id, rival_id), Meeting(last_in_line=now))

    def update_meetings(self, view, now, our_shots_last_tick) -> None:
        for ultima in view.ultimas:
            for rival_id in ultima.targets:
                self.meeting(ultima.id, rival_id, now).last_in_line = now
        # Their shots of last tick first: shots in the same tick were decided independently.
        for ultima in view.ultimas:
            for rival_id in ultima.shot_by:
                meeting = self.meeting(ultima.id, rival_id, now)
                if not meeting.decided:
                    meeting.decided = True
                    self.count(bank_of(rival_id), "attacked")
        for own_id, rival_id in our_shots_last_tick.items():
            self.meeting(own_id, rival_id, now).decided = True      # we shot first: not counted
        for pair, meeting in list(self.meetings.items()):
            if now - meeting.last_in_line > MEETING_GAP_TICKS:
                if not meeting.decided:
                    self.count(bank_of(pair[1]), "peaceful")
                del self.meetings[pair]

    def update_deaths(self, view, our_shots_last_tick) -> None:
        for ultima in view.ultimas:
            newly_dead = ultima.respawn_left > 0 and ultima.id in self.alive_last_tick
            if newly_dead and ultima.shot_by:
                self.count(bank_of(ultima.shot_by[0]), "their_kills")
        still_alive = {u.id for u in view.ultimas if u.respawn_left == 0 and u.id in self.alive_last_tick}
        in_view = {enemy.id for enemy in view.enemies}
        for own_id, rival_id in our_shots_last_tick.items():
            gone = rival_id not in in_view and rival_id in self.seen_last_tick
            if gone and own_id in still_alive and self.could_not_drive_away(own_id, rival_id):
                self.count(bank_of(rival_id), "our_kills")

    def could_not_drive_away(self, own_id, rival_id) -> bool:
        """True if the rival, alive, could not have left our vision in one tick."""
        ours, rival = self.own_last_tick[own_id], self.seen_last_tick[rival_id]
        fastest_rival = rules.UPGRADE_LEVELS["speed"][-1]
        return distance(ours.xy, rival.xy) <= rules.VISION_M - ours.top_speed - fastest_rival
