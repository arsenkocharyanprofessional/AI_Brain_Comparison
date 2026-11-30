"""Play a game with one brain per bank.

Every tick, all 5 views are built first, from the same moment of the game,
and only then do the brains decide. So no brain can react to another
brain's orders of the same tick (ticks are simultaneous).

Every order is checked before the tick is played. Our brains are our own
code, so an order that breaks the rules is a bug: the game stops with a
clear error instead of quietly ignoring it.
"""

from engine.actions import Buy, Collect, Handover, Move, Shoot
from engine.game import play_week
from engine.line_of_fire import targets_in_line_of_fire
from engine.state import Bank, GameState
from engine.view import bank_view, ultima_positions

ALLOWED_ACTIONS = (Move, Collect, Shoot, Buy, Handover)


def check_orders(bank: Bank, orders: dict) -> None:
    ultimas_by_id = {ultima.id: ultima for ultima in bank.ultimas}
    for ultima_id, action in orders.items():
        if ultima_id not in ultimas_by_id:
            raise ValueError(f"Bank {bank.number} gave an order to {ultima_id}, which is not its Ultima")
        if action is None:
            continue  # wait
        if ultimas_by_id[ultima_id].is_dead:
            raise ValueError(f"{ultima_id} is dead and cannot act")
        if not isinstance(action, ALLOWED_ACTIONS):
            raise ValueError(f"{ultima_id} got an unknown action: {action!r}")
        if isinstance(action, (Move, Shoot)):
            unknown = [node for node in action.path if node not in bank.knowledge.streets]
            if unknown:
                raise ValueError(f"{ultima_id} was sent to intersections on no known street: {unknown}")
        if isinstance(action, Handover) and action.receiver not in ultimas_by_id:
            raise ValueError(f"{ultima_id} tried to hand cash to {action.receiver}, which is not its teammate")
        # Collecting away from an own ATM and a handover out of range are refused by engine/cash.py,
        # a shot that breaks the rules by engine/shooting.py, and a purchase
        # that breaks them by engine/shop.py.


def brain_controller(brains: list):
    """The function play_week calls each tick to get every Ultima's action."""

    def controller(state: GameState) -> dict:
        positions = ultima_positions(state)
        targets = targets_in_line_of_fire(state, positions)
        views = [bank_view(state, bank, positions, targets) for bank in state.banks]
        actions = {}
        for bank, brain, view in zip(state.banks, brains, views):
            orders = brain.decide(view) or {}
            check_orders(bank, orders)
            actions.update(orders)
        return actions

    return controller


def play_game(state: GameState, brains: list, recorder=None) -> None:
    """Play the whole week. brains[n] plays bank n (seat n)."""
    if len(brains) != len(state.banks):
        raise ValueError(f"Need {len(state.banks)} brains, got {len(brains)}")
    if len({id(brain) for brain in brains}) != len(brains):
        # One object in two seats would share its memory between two banks.
        raise ValueError("Each bank needs its own brain object")
    play_week(state, brain_controller(brains), recorder)
