"""track_lost: the Pi gave up a plate's track mid-view. It releases that camera's hold and is
reported as an anomaly; whether the plate was taken is decided later, like any departure."""
import json

from fusion_fixtures import event, two_camera_map
from hcdmap_server.__main__ import _track_lost_body
from hcdmap_server.config import Config
from hcdmap_server.fusion.engine import FusionEngine
from hcdmap_server.mqtt.consumer import Consumer

TOPIC = "sushi/pi-1/events/cam_a"
_map = two_camera_map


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


def test_track_lost_releases_the_camera_and_reports_an_anomaly():
    engine = FusionEngine(Config(), _map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    engine.on_event(event("cam_a", "catch_suspected", 7, "red", 10.8))
    [gid] = engine.plates
    assert engine.plates[gid].status == "suspected"

    lost = engine.on_event(_from_pi(_track_lost(7)))

    assert lost.gid == gid and lost.reason == "reconnect_timeout" and not lost.downstream_tracked
    plate = engine.plates[gid]
    assert plate.status == "predicted" and not plate.held
    assert (plate.left_by, plate.lost_seen_at) == ("track_lost", 11.0)
    assert ("cam_a", 7) not in engine._binding
    body = _track_lost_body(Config(), lost)
    assert body["kind"] == "track_lost" and body["camera_id"] == "pi-1/cam_a"


def test_late_upstream_track_lost_keeps_the_plate_moving_downstream():
    engine = FusionEngine(Config(), _map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    engine.on_event(event("cam_b", "entry", 3, "red", 12.0))
    [gid] = engine.plates

    lost = engine.on_event(_from_pi(_track_lost(7)))

    assert lost.downstream_tracked
    plate = engine.plates[gid]
    assert plate.status == "tracked" and list(plate.seen_by) == ["cam_b"]
    assert plate.last_cam == "cam_b" and plate.left_at is None
    engine.tick(12.2)
    first = plate.s
    engine.tick(12.6)
    assert plate.s != first
    assert engine.tick(100.0) == []


def test_a_repeated_track_lost_is_handled_once():
    engine = FusionEngine(Config(), _map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))

    assert engine.on_event(_from_pi(_track_lost(7))) is not None
    assert engine.on_event(_from_pi(_track_lost(7))) is None
    assert len(engine.plates) == 1
    # Same Pi plate ID lost again later (a new track) is a new event.
    engine.on_event(event("cam_a", "entry", 7, "red", 40.0))
    assert engine.on_event(_from_pi(_track_lost(7, last_seen_at=41.0))) is not None
