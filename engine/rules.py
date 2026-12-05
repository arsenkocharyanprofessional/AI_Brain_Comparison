"""Game numbers in one place. Every value comes from the game rules.

All numbers are defaults that we may tune later; change them only here.
"""

# Banks and robots
NUM_BANKS = 5
ULTIMAS_PER_BANK = 4          # setup option; experiments always use 4
STARTING_VAULT_CASH = 1000

# Time
TICKS_PER_DAY = 600
DAYS_PER_WEEK = 5             # Monday to Friday

# ATMs
ATM_CAP = 300
FILL_RATE_MIN = 0.4           # cash per tick
FILL_RATE_MAX = 1.2

# Ultima
SPEED_M_PER_TICK = 35           # 25 until Gate A: too slow for the 3 km map
FULL_CARGO_SPEED_SHARE = 0.7  # speed at full cargo
MAX_HP = 100
ARMOR = 5
FIREPOWER = 20                # a hit does 15: seven hits kill (balancing; 35 and four hits at Gate B)
MIN_DAMAGE = 5
MAX_AMMO = 12
RELOAD_TICKS = 2
SHOT_RANGE_M = 75             # balancing (50 until then)
LINE_OF_FIRE_STRAIGHTNESS = 0.95  # straight line at least this share of the road path
CARGO_CAPACITY = 600
RESPAWN_TICKS = 40
REPAIR_HP_PER_TICK = 4        # while parked at the own vault
AMMO_PRICE = 1                # cash per shot, refilled at the own vault
HANDOVER_RANGE_M = 30          # Convoy: two Ultimas of one bank this close can hand over cash
LOOT_SHARE = 0.6             # killer's share of the victim's cargo, if it fits
VISION_M = 150                # setup option; experiments always use 150

# Shops: 5 upgrades x 3 tiers, bought per Ultima, lasting all week.
# Each list is the stat at tier 0 (no upgrade), 1, 2 and 3.
UPGRADE_LEVELS = {
    "speed": (SPEED_M_PER_TICK, 38, 41, 44),
    "cargo": (CARGO_CAPACITY, 750, 900, 1050),
    "armor": (ARMOR, 8, 11, 14),
    "firepower": (FIREPOWER, 25, 30, 35),
    "ammo": (MAX_AMMO, 16, 20, 24),
}
UPGRADE_PRICES = (100, 150, 200)   # tier 1, 2, 3; the same for every upgrade (step 5.6, measured)
VAULT_RESERVE = 300                # a purchase never takes the vault below this

# What a bank sees of enemies in vision
HEAVY_CARGO_FROM = 300        # cargo label: empty at 0, light below this, heavy from this
