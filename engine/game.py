"""The tick loop: how time moves in a game.

A week is 5 days (Monday to Friday) of 600 ticks each. Every tick:
  1. ATMs fill.
  2. Every Ultima's action is resolved, all from the same starting snapshot,
     in this fixed order: shots, handovers, movement (an Ultima that shot
     may drive on in the same tick), collection, shop purchases, automatic
     vault drop off, then repair and ammo at the vault.
  3. Every Ultima looks around, and its bank learns what it sees.
After the last tick of a day comes the day end. After Friday the game is over.
"""

from engine import rules
from engine.actions import Buy, Collect, Handover, Move, Shoot
from engine.cash import collect, drop_off, hand_over
from engine.death import respawn, respawn_tick
from engine.events import log_event
from engine.movement import move
from engine.shooting import reload_tick, shoot_all
from engine.shop import buy
from engine.state import GameState
from engine.vault import service_at_vault
from engine.view import ultima_positions
from engine.vision import update_knowledge


# Clock

def is_over(state: GameState) -> bool:
    return state.day > rules.DAYS_PER_WEEK


def advance_clock(state: GameState) -> None:
    """Move to the next tick; after the last tick of a day, end the day."""
    if state.tick == rules.TICKS_PER_DAY - 1:
        end_day(state)
    else:
        state.tick += 1


# ATMs

def fill_atms(state: GameState) -> None:
    """Every ATM gains its fill rate, but never goes above the cap."""
    for atm in state.atms_by_node.values():
        atm.cash = min(rules.ATM_CAP, atm.cash + atm.fill_rate)


# Day end

def end_day(state: GameState) -> None:
    """Everyone is teleported home, repaired and reloaded; carried cash is lost.

    ATMs keep their cash overnight and do not fill at night.
    """
    for ultima in all_ultimas(state):
        if ultima.cargo > 0:
            log_event(state, "day_end_loss", ultima=ultima.id, amount=ultima.cargo)
    log_event(state, "day_end", vault_cash=[bank.vault.cash for bank in state.banks])
    for bank in state.banks:
        for ultima in bank.ultimas:
            respawn(ultima, bank.vault.node)   # the dead come home too
    state.day += 1
    state.tick = 0


# One tick

def all_ultimas(state: GameState):
    for bank in state.banks:
        yield from bank.ultimas


def shooting_phase(state: GameState, actions: dict, positions: dict) -> None:
    shots = {ultima_id: action.target for ultima_id, action in actions.items() if isinstance(action, Shoot)}
    shoot_all(state, shots, positions)


def orders_of_the_living(state: GameState, actions: dict) -> dict:
    """Orders were given before the shots; an Ultima killed this tick carries out none of them."""
    dead = {ultima.id for ultima in all_ultimas(state) if ultima.is_dead}
    return {ultima_id: action for ultima_id, action in actions.items() if ultima_id not in dead}


def handover_phase(state: GameState, actions: dict, positions: dict) -> None:
    handovers = {ultima_id: action.receiver for ultima_id, action in actions.items() if isinstance(action, Handover)}
    passed_on = set(handovers) & set(handovers.values())
    if passed_on:
        # Cash that is handed on in the tick it arrives would depend on the order.
        raise ValueError(f"These Ultimas both give and receive cash in one tick: {sorted(passed_on)}")
    ultimas = {ultima.id: ultima for ultima in all_ultimas(state)}
    for giver_id, receiver_id in sorted(handovers.items()):
        amount = hand_over(ultimas[giver_id], ultimas[receiver_id], positions)
        if amount > 0:
            log_event(state, "handover", ultima=giver_id, receiver=receiver_id, amount=amount)


def movement_phase(state: GameState, actions: dict) -> None:
    for ultima in all_ultimas(state):
        action = actions.get(ultima.id)
        if isinstance(action, Move):
            move(state.graph, ultima, action)
        elif isinstance(action, Shoot) and action.path:
            move(state.graph, ultima, Move(action.path))   # it shot first, now it drives on


def collection_phase(state: GameState, actions: dict) -> None:
    for ultima in all_ultimas(state):
        if isinstance(actions.get(ultima.id), Collect):
            amount = collect(state, ultima)
            log_event(state, "collect", ultima=ultima.id, atm=ultima.node, amount=amount)


def buying_phase(state: GameState, actions: dict) -> None:
    for ultima in all_ultimas(state):
        action = actions.get(ultima.id)
        if isinstance(action, Buy):
            buy(state, ultima, action.upgrade)


def drop_off_phase(state: GameState) -> None:
    for ultima in all_ultimas(state):
        amount = drop_off(state, ultima)
        if amount > 0:
            log_event(state, "deliver", ultima=ultima.id, amount=amount)


def play_tick(state: GameState, actions: dict | None = None) -> None:
    """Play one tick. actions maps an Ultima id to its action for this tick."""
    actions = actions or {}
    fill_atms(state)
    positions = ultima_positions(state)   # start of tick: shots and handovers use these
    shooting_phase(state, actions, positions)
    actions = orders_of_the_living(state, actions)   # killed by a shot: it does nothing else
    handover_phase(state, actions, positions)
    movement_phase(state, actions)
    collection_phase(state, actions)
    buying_phase(state, actions)
    drop_off_phase(state)
    service_at_vault(state)   # repair and ammo for Ultimas parked at their vault
    update_knowledge(state)   # everyone looks around from their new spot
    reload_tick(state)
    respawn_tick(state)
    advance_clock(state)


def play_week(state: GameState, controller=None, recorder=None) -> None:
    """Play the whole week.

    controller(state) returns the actions for the next tick (this is where
    the brains plug in). recorder, if given, saves a replay frame after each tick.
    """
    if recorder is not None:
        recorder.record(state)
    while not is_over(state):
        actions = controller(state) if controller is not None else {}
        play_tick(state, actions)
        if recorder is not None:
            recorder.record(state)
