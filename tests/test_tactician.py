"""Tactician part 2 check: the brain that plans its fights with Expectimax."""

from engine.actions import Move, Shoot
from engine.geometry import distance, node_xy
from engine.runner import play_game
from engine.state import Ultima, create_state_from_file
from engine.vision import learn
from brains.hunter import Hunter
from brains.planner import Planner
from brains.tactician import Tactician, street_path
from tests.test_fighting import view_of
from tests.test_line_of_fire import on_street, straight_streets


def scene(gap_m, their_cargo=0.0, their_hp=100, shot_at_us=True):
    """Our B0-U0 and their B1-U0 on a straight street, gap_m apart; they just shot at us."""
    state = create_state_from_file(1)
    street = next(straight_streets(state, 80))
    ours = on_street(0, street, 10)
    theirs = on_street(1, street, 10 + gap_m)
    theirs.cargo, theirs.hp = their_cargo, their_hp
    if shot_at_us:
        ours.shot_by = (theirs.id,)
    state.banks[0].ultimas[0] = ours
    state.banks[1].ultimas[0] = theirs
    learn(state, state.banks[0].knowledge, list(state.graph.nodes))   # placed off its known map otherwise
    return state, ours, theirs, street


def test_shoots_back_and_logs_why():
    state, ours, theirs, _ = scene(30)
    brain = Tactician()
    order = brain.decide(view_of(state, 0))[ours.id]
    assert isinstance(order, Shoot) and order.target == theirs.id
    entry = brain.decisions[-1]
    assert entry["ultima"] == ours.id and entry["rival"] == theirs.id
    assert "expected cash of each option" in entry["text"] and brain.tactics_nodes > 0


def test_never_starts_a_fight():
    state, ours, theirs, _ = scene(30, their_cargo=450, shot_at_us=False)
    brain = Tactician()
    assert not isinstance(brain.decide(view_of(state, 0))[ours.id], Shoot)
    assert brain.decisions == []


def test_chases_a_wounded_rival_carrying_loot():
    # Two hits kill it, it carries heavy cash, and it is slower than us: worth chasing.
    state, ours, theirs, street = scene(40, their_cargo=450, their_hp=40)
    brain = Tactician()
    order = brain.decide(view_of(state, 0))[ours.id]
    assert brain.decisions[-1]["moves"][ours.id] == "toward"
    assert isinstance(order, Shoot) and order.path[-1] == street[1]   # drives where it heads


def test_the_nearest_teammate_comes_to_help():
    state, ours, theirs, _ = scene(30)
    rival_xy = node_xy(state.graph, theirs.node)
    near = next(n for n in sorted(state.graph.nodes)
                if 150 < distance(node_xy(state.graph, n), rival_xy) < 300)
    state.banks[0].ultimas[1] = Ultima("B0-U1", 0, near, None, 0.0)
    brain = Tactician()
    order = brain.decide(view_of(state, 0))["B0-U1"]
    assert isinstance(order, Move) and order.path[-1] == ours.edge[1]     # where the attacked one heads
    assert brain.fight.help_ticks == 1
    helps = [d for d in brain.decisions if d["how"] == "drives to help"]
    assert [d["ultima"] for d in helps] == ["B0-U1"] and helps[0]["text"].startswith(f"B0-U1 drives to help {ours.id}")
    brain.decide(view_of(state, 0))
    assert len([d for d in brain.decisions if d["how"] == "drives to help"]) == 1   # the same helper: logged once


def test_the_attacked_ultima_runs_toward_its_helper():
    # The helper waits just behind us, beyond the end of our street: running there turns us
    # around, away from the rival, so the two meet.
    state, ours, theirs, street = scene(30)
    graph = state.graph
    rival = next(e for e in view_of(state, 0).enemies if e.id == theirs.id)
    behind = max((n for n in graph.successors(street[0]) if n != street[1]),
                 key=lambda n: distance(node_xy(graph, n), rival.xy))
    state.banks[0].ultimas[1] = Ultima("B0-U1", 0, behind, None, 0.0)
    view = view_of(state, 0)
    me, helper = (next(u for u in view.ultimas if u.id == name) for name in (ours.id, "B0-U1"))
    path, home_m = Tactician().fight.way_away(view, me, rival, helper)
    assert path == (street[0], behind) and home_m is None


def test_driving_away_or_toward_picks_the_right_end_of_the_street():
    state, ours, theirs, street = scene(30)
    view = view_of(state, 0)
    rival = next(e for e in view.enemies if e.id == theirs.id)
    me = next(u for u in view.ultimas if u.id == ours.id)
    assert street_path(view, me, rival, away=True)[0] == street[0]    # the end behind us
    assert street_path(view, me, rival, away=False) == (street[1],)    # past the rival, then stop


def test_a_full_week_against_the_hunter_never_shoots_first():
    state = create_state_from_file(1)
    brain = Tactician()
    play_game(state, [brain, Hunter(), Planner(), Planner(), Planner()])
    assert brain.decisions and brain.tactics_nodes > 0
    shot_at_us_by = set()
    for event in state.events:
        if event["type"] != "shot":
            continue
        if event["target"].startswith("B0-"):
            shot_at_us_by.add(event["shooter"])
        if event["shooter"].startswith("B0-"):
            assert event["target"] in shot_at_us_by      # only rivals that attacked us
