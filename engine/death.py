"""Death, loot and respawn (the game rules, Death and Ticks).

* An Ultima dies when its HP reaches 0.
* The killer is the Ultima that did the most damage to it in that tick
  (several may hit it at once). A tie is settled by a fair coin flip from
  the game's own seeded dice, so no seat is favoured and a replay is still
  always the same.
* The killer takes 60 percent of the victim's cargo, as much as fits in its
  free space; the rest is lost. If the killer died in the same tick (two
  Ultimas killing each other), nobody loots and both cargos are lost.
* A dead Ultima is off the map: it cannot act, see, be seen or be shot.
  It comes back at its vault 40 ticks later (dying on tick 10, it acts
  again on tick 50) with full HP and ammo and empty cargo. The day end
  brings everyone home anyway, the dead included.
"""

import random

from engine import rules
from engine.events import log_event
from engine.state import GameState, Ultima


def killer_of(damage_by_shooter: dict, tie_dice: random.Random) -> str:
    """The shooter who did the most damage this tick; a fair coin flip on a tie."""
    most = max(damage_by_shooter.values())
    top = sorted(shooter for shooter, dealt in damage_by_shooter.items() if dealt == most)
    if len(top) == 1:
        return top[0]
    return tie_dice.choice(top)   # sorted first, so the same seed always picks the same one


def tie_dice(state: GameState) -> random.Random:
    """Dice used only for loot ties, kept apart from every Ultima's shot dice."""
    if "loot ties" not in state.shot_dice:
        state.shot_dice["loot ties"] = random.Random(f"loot-ties-{state.shot_seed}")
    return state.shot_dice["loot ties"]


def loot(victim: Ultima, killer: Ultima) -> float:
    """Move the killer's share of the victim's cargo. Returns the amount taken."""
    free_space = killer.cargo_capacity - killer.cargo
    taken = min(rules.LOOT_SHARE * victim.cargo, free_space)
    killer.cargo += taken
    return taken


def resolve_deaths(state: GameState, ultimas: dict, damage_by_target: dict) -> None:
    """After this tick's shots: everyone at 0 HP dies and the top damage dealer loots.

    damage_by_target: target id -> {shooter id: damage dealt this tick}.
    """
    victims = [target_id for target_id in damage_by_target if ultimas[target_id].hp == 0]
    for victim_id in victims:
        victim = ultimas[victim_id]
        killer_id = killer_of(damage_by_target[victim_id], tie_dice(state))
        killer_died_too = killer_id in victims
        taken = 0.0 if killer_died_too else loot(victim, ultimas[killer_id])
        log_event(state, "death", victim=victim_id, killer=killer_id,
                  loot=taken, lost=victim.cargo - taken)
        victim.cargo = 0.0
        victim.respawn_left = rules.RESPAWN_TICKS


def respawn(ultima: Ultima, vault_node: int) -> None:
    ultima.node = vault_node
    ultima.edge = None
    ultima.progress_m = 0.0
    ultima.hp = rules.MAX_HP
    ultima.ammo = ultima.max_ammo
    ultima.cargo = 0.0
    ultima.reload_left = 0
    ultima.shot_by = ()
    ultima.respawn_left = 0


def respawn_tick(state: GameState) -> None:
    """One tick passes for the dead (at the end of every tick); some come back."""
    for bank in state.banks:
        for ultima in bank.ultimas:
            if not ultima.is_dead:
                continue
            ultima.respawn_left -= 1
            if ultima.respawn_left == 0:
                respawn(ultima, bank.vault.node)
                log_event(state, "respawn", ultima=ultima.id)
