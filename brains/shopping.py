"""Buying upgrades (shared base): the buy rule every brain uses.

Buy rule (the game rules, Shops): buy only if the expected gain before Friday
beats the price plus the time lost driving to the shop.

* Expected gain = what the next tier is worth per tick for one Ultima
  (a measured table, one per brain personality) times the ticks left in
  the week. So the same upgrade is worth less every day, and buying stops
  near Friday on its own.
* Detour = driving from the vault to the shop, valued at the cash an
  Ultima brings home per tick of work (INCOME_PER_ULTIMA_TICK). Only the
  way there counts: from the shop the Ultima goes straight to work
  (balancing; the way back was counted too before, so buying almost never
  paid).
* The vault must keep its reserve (300) after paying.

Only an Ultima that is free and standing at the vault considers a trip to
the shop. At the shop it keeps buying, one tier per tick, while the rule
says yes, and then goes back to work from there.
"""

from brains.astar import astar
from brains.driving import standing_at
from engine import rules
from engine.actions import Buy
from engine.shop import can_afford, next_price

# shortcut: the Planner brought home about 12000 per bank per week at Gate A,
# which is about 1 cash per Ultima per tick; measure per brain if it matters.
INCOME_PER_ULTIMA_TICK = 1.0


def week_ticks_left(view) -> int:
    return (rules.DAYS_PER_WEEK - view.day) * rules.TICKS_PER_DAY + view.ticks_left


class Shopper:
    def __init__(self, driver, value_per_tick: dict, log=None):
        """value_per_tick: upgrade name -> worth per tick for one Ultima, per tier (tier 1 first).

        log: the brain's DecisionLog (brains/decision_log.py), or None to log nothing.
        """
        self.driver = driver
        self.value_per_tick = value_per_tick
        self.log = log
        self.going_to = {}          # Ultima id -> shop it drives to
        self.search_nodes = 0       # thinking cost: route searches to shops

    def forget(self, ultima_id) -> None:
        self.going_to.pop(ultima_id, None)

    def orders(self, view, free_ids) -> dict:
        """Orders for Ultimas that shop this tick; every other Ultima is left to the plan."""
        orders = {}
        cash = view.vault_cash      # two Ultimas may buy in the same tick
        for ultima in view.ultimas:
            shop = self.going_to.get(ultima.id)
            if shop is not None and standing_at(ultima, shop):
                upgrade = self.best_upgrade(view, ultima, cash, detour_ticks=0)
                if upgrade is None:
                    self.forget(ultima.id)      # done: back to work from here
                else:
                    orders[ultima.id] = Buy(upgrade)
                    cash -= next_price(ultima, upgrade)
            elif shop is not None:
                orders[ultima.id] = self.driver.move_to(view, ultima, shop)
            elif ultima.id in free_ids and standing_at(ultima, view.vault_node):
                self.consider_shopping(view, ultima, cash, orders)
        return orders

    def consider_shopping(self, view, ultima, cash, orders) -> None:
        if self.best_upgrade(view, ultima, cash, detour_ticks=0) is None:
            return  # nothing worth it even without the drive: skip the route search
        shop, meters = self.nearest_shop(view)
        if shop is None:
            return
        detour_ticks = meters / ultima.top_speed     # there only: it goes to work from the shop
        if detour_ticks >= view.ticks_left:
            return
        upgrade = self.best_upgrade(view, ultima, cash, detour_ticks)
        if upgrade is not None:
            self.going_to[ultima.id] = shop
            orders[ultima.id] = self.driver.move_to(view, ultima, shop)
            if self.log is not None:
                tier = ultima.upgrades.get(upgrade, 0) + 1
                self.log.record(view, ultima.id, "drives to a shop",
                                f"{upgrade} tier {tier} is worth about {self.gain(view, ultima, upgrade):.0f} "
                                f"before Friday, more than its price {next_price(ultima, upgrade)} "
                                f"plus {detour_ticks:.0f} ticks of driving")

    def nearest_shop(self, view):
        """The known shop with the shortest drive from the vault, and that drive in meters."""
        best_shop, best_meters = None, None
        for shop in sorted(view.shops):
            result = astar(view.known_map, view.vault_node, shop)
            self.search_nodes += result.nodes_expanded
            if result.route is not None and (best_meters is None or result.route.length_m < best_meters):
                best_shop, best_meters = shop, result.route.length_m
        return best_shop, best_meters

    def best_upgrade(self, view, ultima, cash: float, detour_ticks: float) -> str | None:
        """The affordable upgrade whose gain before Friday beats price plus detour by the most."""
        best, best_margin = None, 0.0
        for upgrade in self.value_per_tick:
            price = next_price(ultima, upgrade)
            if price is None or not can_afford(cash, price):
                continue
            margin = self.gain(view, ultima, upgrade) - price - detour_ticks * INCOME_PER_ULTIMA_TICK
            if margin > best_margin:
                best, best_margin = upgrade, margin
        return best

    def gain(self, view, ultima, upgrade: str) -> float:
        """What the next tier of this upgrade brings one Ultima before Friday."""
        tier = ultima.upgrades.get(upgrade, 0)
        return self.value_per_tick[upgrade][tier] * week_ticks_left(view)
