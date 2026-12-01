"""track_lost: the Pi gave up a plate's track mid-view. It clears that camera's state and is
reported as an anomaly, but never becomes a crossing, a pickup or a table count."""
import json

from hcdmap_server.__main__ import _track_lost_body
from hcdmap_server.config import Config
from hcdmap_server.fusion.engine import FusionEngine
from hcdmap_server.mqtt.consumer import Consumer
from test_multi_plate_realtime import event
from test_pickup_wiring import _map

TOPIC = "sushi/pi-1/events/cam_a"


def _track_lost(plate_id: int, last_seen_at: float = 11.0):
    payload = {
        "event": "track_lost", "plate_id": plate_id, "class": "red", "color": "#e0564c",
        "reason": "reconnect_timeout", "missing_seconds": 3.5, "last_progress": 0.42,
        "last_seen_at": last_seen_at,
    }
    return Consumer(Config())._parse(TOPIC, json.dumps(payload).encode())


def _from_pi(ev):
    """The fixture map names cameras without a Pi prefix, as the main loop's mapping does."""
    return ev.model_copy(update={"camera_id": "cam_a"})


def test_track_lost_clears_the_suspected_mark_without_counting_a_pickup():
    engine = FusionEngine(Config(), _map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    engine.on_event(event("cam_a", "catch_suspected", 7, "red", 10.8))
    [gid] = engine.plates
    assert engine.plates[gid].status == "suspected"

    lost = engine.on_event(_from_pi(_track_lost(7)))

    assert lost.gid == gid and lost.reason == "reconnect_timeout" and not lost.downstream_tracked
    plate = engine.plates[gid]
    assert plate.status == "predicted" and "cam_a" not in plate.seen_by
    assert ("cam_a", 7) not in engine._binding
    assert gid in engine._handoffs["cam_b"]          # kept for the downstream handoff
    assert gid not in engine.offbelt_gids
    assert not engine.matcher.log_for("cam_a").crossings
    assert engine.tick(10.0 + 5 * engine.travel.loop_seconds_estimate()) == []
    body = _track_lost_body(Config(), lost)
    assert body["kind"] == "track_lost" and body["camera_id"] == "pi-1/cam_a"


def test_late_upstream_track_lost_keeps_the_plate_moving_downstream():
    engine = FusionEngine(Config(), _map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0, "h-1"))
    engine.on_event(event("cam_b", "entry", 3, "red", 12.0, "h-1"))
    [gid] = engine.plates

    lost = engine.on_event(_from_pi(_track_lost(7)))

    assert lost.downstream_tracked
    plate = engine.plates[gid]
    assert plate.status == "tracked" and list(plate.seen_by) == ["cam_b"]
    assert engine._binding[("cam_b", 3)] == gid
    assert gid not in engine._handoffs.get("cam_b", [])
    engine.tick(12.2)
    first = plate.s
    engine.tick(12.6)
    assert plate.s != first
    assert not engine.matcher.log_for("cam_a").crossings


def test_a_repeated_track_lost_is_handled_once():
    engine = FusionEngine(Config(), _map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))

    assert engine.on_event(_from_pi(_track_lost(7))) is not None
    assert engine.on_event(_from_pi(_track_lost(7))) is None
    [gid] = engine.plates
    assert engine._handoffs["cam_b"].count(gid) == 1
    # Same Pi plate ID lost again later (a new track) is a new event.
    engine.on_event(event("cam_a", "entry", 7, "red", 40.0))
    assert engine.on_event(_from_pi(_track_lost(7, last_seen_at=41.0))) is not None
