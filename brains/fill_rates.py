"""Learning how fast each own ATM fills (shared base).

What a bank can know (CLAUDE.md): every ATM fills at a fixed hidden rate,
drawn evenly between 0.4 and 1.2 cash per tick, up to a cap of 300, and
starts Monday empty. A bank sees an own ATM's cash only while one of its
Ultimas stands there.

The learner keeps, for every own ATM, the range of rates still possible
(at first 0.4 to 1.2) and the last cash level it saw there. On each new
look it compares the cash now with the cash last time:
* Below the cap: the ATM filled freely the whole time, so
  rate = cash gained / ticks passed. That is the exact rate.
* At the cap: the ATM may have been full for a while, so we only learn
  that the rate is at least (cap - cash last time) / ticks passed.

The estimate is the middle of the remaining range. With an even prior this
is the expected rate given what was seen (a simple Bayesian update).
"""

from dataclasses import dataclass

from engine import rules

# Cash at or above this counts as "at the cap" (cash is a float).
FULL_EPSILON = 1e-6


def global_tick(view) -> int:
    """Ticks since Monday morning. ATMs fill once per tick and never at night."""
    return (view.day - 1) * rules.TICKS_PER_DAY + view.tick


@dataclass
class Sighting:
    tick: int                 # global tick of the look
    cash: float
    exact: bool = True        # False when the level is only a guess (after collecting unseen)


class FillRateLearner:
    def __init__(self):
        self.low = {}             # ATM node -> lowest rate still possible
        self.high = {}            # ATM node -> highest rate still possible
        self.last = {}            # ATM node -> Sighting

    def start_tracking(self, node: int) -> None:
        self.low[node] = rules.FILL_RATE_MIN
        self.high[node] = rules.FILL_RATE_MAX
        # Nobody but this bank collects here, and ATMs start Monday empty.
        self.last[node] = Sighting(0, 0.0)

    def observe(self, view) -> None:
        """Call once every tick, before deciding."""
        for node, owner in view.atm_owners.items():
            if owner == view.bank and node not in self.low:
                self.start_tracking(node)
        now = global_tick(view)
        for node, cash in view.atm_cash_here.items():
            before = self.last[node]
            if before.exact and now > before.tick:
                self.learn(node, before, cash, now - before.tick)
            self.last[node] = Sighting(now, cash)

    def learn(self, node: int, before: Sighting, cash: float, ticks: int) -> None:
        gained_per_tick = (cash - before.cash) / ticks
        if cash < rules.ATM_CAP - FULL_EPSILON:
            self.low[node] = self.high[node] = gained_per_tick
        else:
            self.low[node] = min(self.high[node], max(self.low[node], gained_per_tick))

    def collected(self, view, node: int, cash_left: float) -> None:
        """Call when ordering a Collect: the cash level is about to drop.

        cash_left is the caller's guess of what stays behind. Usually the
        Ultima is still there next tick and sees the real level; if not (the
        day ended), the guess is used for planning but never for learning.
        """
        self.last[node] = Sighting(global_tick(view) + 1, cash_left, exact=False)

    def rate(self, node: int) -> float:
        return (self.low[node] + self.high[node]) / 2

    def is_exact(self, node: int) -> bool:
        return self.low[node] == self.high[node]

    def expected_cash(self, node: int, at_tick: int) -> float:
        """Cash we expect at this own ATM at a global tick, from the last look."""
        last = self.last[node]
        grown = last.cash + self.rate(node) * max(0, at_tick - last.tick)
        return min(rules.ATM_CAP, grown)
