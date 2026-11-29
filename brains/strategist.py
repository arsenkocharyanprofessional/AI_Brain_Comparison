"""The Strategist: the Planner plus game theory (the calculating opportunist, CLAUDE.md, Strategist).

* Beliefs (brains/beliefs.py): for every rival bank, how often it shoots
  first when we meet (aggression) and how often a deadly fight with it
  kills ours (strength), learned from everything it sees.
* Attack or avoid (brains/payoffs.py): an Ultima with a loaded rival in
  line of fire fills a small payoff table and attacks when the attack row
  is worth more than the avoid row. It never hunts, waits in ambush or
  plans meeting points; once it attacks it may follow the rival for up to
  CHASE_TICKS while it stays in sight (Arsen, before building), shooting
  whenever it can. It keeps its trip and goes back to it afterwards.
* Bolder near the day's end (backward induction from the day end): every
  Ultima is home and alive again at tick 600, so a death late in the day
  costs only the ticks left (at most the 40 dead ticks). And cash that
  cannot reach the vault before the day ends is lost anyway, so it is
  neither worth taking nor worth protecting.
* Safer routes: streets near where Ultimas of dangerous banks were seen
  lately cost more in its route search, so its Ultimas drive around them
  when the detour is short.
* Reactive buying: armor tier 1 becomes worth buying once the bank is
  attacked often (the Planner's table otherwise).

The default fight rule (shoot back, flee at 40 HP) still comes first for
every Ultima. Every attack decision is logged with its table.
"""

from brains.astar import astar, street_length
from brains.beliefs import RivalBeliefs
from brains.exploration import heading_to
from brains.expected_value import expected_loot
from brains.fighting import can_shoot
from brains.fill_rates import global_tick
from brains.payoffs import payoff_table
from brains.planner import TIME_MARGIN_TICKS, UPGRADE_VALUES, Planner
from brains.shopping import INCOME_PER_ULTIMA_TICK, Shopper
from engine import rules
from engine.actions import Collect, Shoot
from engine.geometry import distance, node_xy
from engine.movement import speed_with_cargo

CHASE_TICKS = 10              # Arsen's short chase; also how long the table's fights last
DANGER_MEMORY_TICKS = 60      # how long a sighting keeps streets dangerous
DANGER_RADIUS_M = rules.VISION_M
# First guess, measured in part 3: a street next to a bank that always
# attacks and is as strong as us costs 3 times its length.
ROUTE_DANGER_WEIGHT = 2.0
WEEK_TICKS = rules.DAYS_PER_WEEK * rules.TICKS_PER_DAY
# Armor tier 1, measured for the Tactician (part 3): +236 a week for the
# bank against about 4 attacks a week, so about 59 / 4 for one Ultima for
# each attack a week on the bank.
ARMOR_WORTH_PER_WEEKLY_ATTACK = 236 / 4 / 4
# shortcut: the attack rate starts as if one quiet day had been watched
# already, so one early attack does not buy armor for the whole bank.
QUIET_START_TICKS = rules.TICKS_PER_DAY


class Strategist(Planner):
    name = "Strategist"
    route_danger_weight = ROUTE_DANGER_WEIGHT     # 0 turns safer routes off (measuring only)

    def __init__(self):
        super().__init__()
        self.driver.street_cost = self.street_cost   # the fight rule and the shopper drive with it too
        self.shopper = Shopper(self.driver, {**UPGRADE_VALUES, "armor": (0.0, 0.0, 0.0)})
        self.beliefs = RivalBeliefs()
        self.last_shots = {}        # own Ultima id -> rival it shot at last tick (for the beliefs)
        self.chases = {}            # own Ultima id -> (rival id, ticks of chase left)
        self.danger_spots = {}      # rival id -> (where it was seen, week tick, its bank)
        self.dangers = []           # (where, danger 0 to 1) for the route search, from danger_spots
        self.decisions = []         # the decision log: dicts with day, tick, ultima, text (and the numbers)
        self.strategy_nodes = 0     # thinking cost: fight states in the payoff tables
        self.chase_ticks = 0        # personality stats: ticks spent following a rival

    # Each tick

    def decide(self, view) -> dict:
        self.beliefs.observe(view, self.last_shots)
        self.remember_danger(view)
        self.update_armor_value(view)
        orders = super().decide(view)
        self.last_shots = {ultima_id: order.target for ultima_id, order in orders.items()
                           if isinstance(order, Shoot)}
        return orders

    def work_orders(self, calm) -> dict:
        orders = super().work_orders(calm)
        for ultima in calm.ultimas:
            rival = self.chased_rival(calm, ultima)
            if rival is None:
                rival = self.new_attack(calm, ultima, orders.get(ultima.id))
            if rival is not None:
                shoot_at = rival.id if rival.id in ultima.targets else None
                orders[ultima.id] = self.fight.chase_order(calm, ultima, shoot_at, rival)
        return orders

    def start_day(self, view) -> None:
        super().start_day(view)
        self.chases.clear()         # everyone starts the day at home
        self.danger_spots.clear()
        self.dangers = []

    def forget_the_dead(self, view) -> None:
        super().forget_the_dead(view)
        for ultima in view.ultimas:
            if ultima.respawn_left > 0:
                self.chases.pop(ultima.id, None)

    def stop_work(self, ultima_id) -> None:
        super().stop_work(ultima_id)
        self.chases.pop(ultima_id, None)    # fleeing: the chase is off

    # Attack or avoid

    def chased_rival(self, view, ultima):
        """The sighting of the rival this Ultima is chasing, or None once the chase is over."""
        if ultima.id not in self.chases:
            return None
        rival_id, ticks_left = self.chases[ultima.id]
        rival = next((enemy for enemy in view.enemies if enemy.id == rival_id), None)
        if rival is None or ticks_left == 0:
            del self.chases[ultima.id]      # lost from sight (or dead), or chased long enough
            return None
        self.chases[ultima.id] = (rival_id, ticks_left - 1)
        self.chase_ticks += 1
        return rival

    def new_attack(self, view, ultima, planned_order):
        """The loaded rival in line of fire most worth attacking now, or None."""
        if ultima.id in self.fight.shots or not can_shoot(ultima) or isinstance(planned_order, Collect):
            return None             # already shooting back, cannot shoot, or a collect keeps its tick
        best, best_margin = None, 0.0
        for rival in view.enemies:
            if rival.id not in ultima.targets or rival.cargo_label == "empty":
                continue
            table = self.table_for(view, ultima, rival)
            margin = table.attack_value - table.avoid_value
            if table.attack and margin > best_margin:
                best, best_margin = (rival, table), margin
        if best is None:
            return None
        rival, table = best
        self.log(view, ultima, rival, table)
        self.chases[ultima.id] = (rival.id, CHASE_TICKS - 1)   # this tick is the first of the chase
        return rival

    def table_for(self, view, ultima, rival):
        loot, own_loss = self.stakes(view, ultima, rival)
        table, nodes = payoff_table(
            ultima, rival, distance(ultima.xy, rival.xy), CHASE_TICKS,
            aggression=self.beliefs.aggression(rival.bank), strength=self.beliefs.strength(rival.bank),
            loot=loot, own_loss=own_loss)
        self.strategy_nodes += nodes
        return table

    def stakes(self, view, ultima, rival) -> tuple[float, float]:
        """(loot if we win, what we lose if we die), as late in the day as it is now."""
        loot = expected_loot(ultima, rival)
        home_in_time = self.home_in_time(view, ultima, ultima.cargo + loot)
        if not home_in_time:
            loot = 0.0              # it would be lost at the day end anyway
        cargo_at_risk = ultima.cargo if home_in_time else 0.0
        dead_ticks = min(rules.RESPAWN_TICKS, view.ticks_left)     # the day end brings everyone back
        return loot, cargo_at_risk + dead_ticks * INCOME_PER_ULTIMA_TICK

    def home_in_time(self, view, ultima, cargo: float) -> bool:
        """Can it fight the whole chase and still bring this cargo home before the day ends?"""
        result = astar(view.known_map, heading_to(ultima), view.vault_node)
        self.measure_nodes += result.nodes_expanded
        if result.route is None:
            return False
        speed = speed_with_cargo(min(cargo, ultima.cargo_capacity), ultima.cargo_capacity, ultima.top_speed)
        ticks_needed = CHASE_TICKS + result.route.length_m / speed + TIME_MARGIN_TICKS
        return ticks_needed < view.ticks_left

    def log(self, view, ultima, rival, table) -> None:
        text = f"{ultima.id} attacks {rival.id} ({rival.cargo_label}): {table.reason()}"
        self.decisions.append({"day": view.day, "tick": view.tick, "ultima": ultima.id, "text": text,
                               "how": "attacks", "target": rival.id,
                               "attack_value": table.attack_value, "avoid_value": table.avoid_value,
                               "aggression": table.aggression, "strength": table.strength})

    # Safer routes

    def remember_danger(self, view) -> None:
        now = global_tick(view)
        for enemy in view.enemies:
            self.danger_spots[enemy.id] = (enemy.xy, now, enemy.bank)
        for rival_id in [r for r, (_, seen, _) in self.danger_spots.items() if now - seen > DANGER_MEMORY_TICKS]:
            del self.danger_spots[rival_id]
        self.dangers = [(xy, self.bank_danger(bank)) for xy, _, bank in self.danger_spots.values()]

    def bank_danger(self, bank: int) -> float:
        """0 to 1: the chance it attacks, weighted by how strong it is (strength 50 percent: as is)."""
        return min(1.0, self.beliefs.aggression(bank) * 2 * self.beliefs.strength(bank))

    def street_cost(self, graph, start: int, end: int) -> float:
        """Route search cost: the street's length, raised when it leads near a dangerous sighting."""
        end_xy = node_xy(graph, end)
        near = [danger for xy, danger in self.dangers if distance(xy, end_xy) <= DANGER_RADIUS_M]
        danger = max(near, default=0.0)
        return street_length(graph, start, end) * (1 + self.route_danger_weight * danger)

    # Reactive buying

    def update_armor_value(self, view) -> None:
        attacks = sum(counts["attacked"] for counts in self.beliefs.counts.values())
        attacks_per_week = attacks / (global_tick(view) + QUIET_START_TICKS) * WEEK_TICKS
        worth_per_tick = ARMOR_WORTH_PER_WEEKLY_ATTACK * attacks_per_week / WEEK_TICKS
        self.shopper.value_per_tick["armor"] = (worth_per_tick, 0.0, 0.0)
