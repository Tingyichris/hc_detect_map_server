"""Plates are forgotten once their pickup is emitted or they stay unseen for a loop."""
from hcdmap_server.config import Config
from hcdmap_server.fusion.engine import FusionEngine
from hcdmap_server.fusion.pickup import detect
from test_multi_plate_realtime import event
from test_pickup_wiring import _map


def _engine() -> FusionEngine:
    return FusionEngine(Config(), _map())


def test_emitted_pickup_is_forgotten_and_never_leaks_into_offbelt():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0, "h-1"))
    engine.on_event(event("cam_a", "catch", 7, "red", 11.0))
    [uc] = engine.tick(20.0)
    pickup = detect(uc, engine.map, camera_states={}, offbelt_gids=engine.offbelt_gids,
                    coldstart_done=False)
    assert pickup.method == "offbelt_confirmed"

    engine.mark_pickup_emitted(pickup.gid)

    assert engine.plates == {}
    assert engine.offbelt_gids == set()
    assert engine._handoff_bindings == {}


def test_caught_plate_seen_again_downstream_is_no_longer_offbelt():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0, "h-1"))
    engine.on_event(event("cam_a", "catch", 7, "red", 11.0))
    engine.on_event(event("cam_b", "entry", 3, "red", 12.0, "h-1"))

    [gid] = engine.plates
    assert engine.plates[gid].status == "tracked"
    assert gid not in engine.offbelt_gids


def test_unresolved_plate_is_dropped_after_a_loop_once_its_crossing_is_decided():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    engine.on_event(event("cam_a", "catch", 7, "red", 11.0))
    loop_seconds = engine.travel.loop_seconds_estimate()

    # Turn segment: the overdue crossing yields no pickup, yet it must still reach detect.
    [uc] = engine.tick(11.0 + 2 * loop_seconds)
    assert uc.crossing.gid in engine.plates and uc.crossing.gid in engine.offbelt_gids

    engine.tick(11.0 + 2 * loop_seconds + 0.5)
    assert engine.plates == {}
    assert engine.offbelt_gids == set()


def test_plate_still_in_view_is_never_expired():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    engine.tick(10.0 + 1000.0)
    assert len(engine.plates) == 1
