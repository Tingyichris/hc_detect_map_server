import pytest

from hcdmap_server.config import Config
from hcdmap_server.fusion.engine import FusionEngine
from hcdmap_server.fusion.visibility import is_plate_visible

from test_multi_plate_realtime import event
from test_pickup_wiring import _map


@pytest.mark.parametrize("terminal_event", ["exit", "track_lost"])
def test_prediction_expires_visually_and_late_handoff_keeps_gid(terminal_event):
    cfg = Config()
    engine = FusionEngine(cfg, _map())
    handoff_id = "shared-plate"
    engine.on_event(event("cam_a", "entry", 1, "red", 10, handoff_id))
    gid = engine._binding[("cam_a", 1)]
    plate = engine.plates[gid]
    plate.pending_until = 0.0  # Exercise a plate already visible after an earlier handoff.
    plate.motion_held = False
    engine.on_event(event("cam_a", terminal_event, 1, "red", 11, handoff_id))

    grace = cfg.fusion.match_window_s
    deadline = plate.motion_started_at + plate.motion_duration_s + grace
    assert is_plate_visible(plate, deadline - 0.01, grace)
    assert not is_plate_visible(plate, deadline, grace)
    assert gid in engine.plates

    now = deadline + 0.1
    engine.on_event(event("cam_b", "entry", 2, "red", now, handoff_id))
    assert engine._binding[("cam_b", 2)] == gid
    assert is_plate_visible(engine.plates[gid], now, grace)


def test_unmatched_entry_reveals_at_camera_after_waiting():
    engine = FusionEngine(Config(), _map())
    engine.on_event(event("cam_a", "entry", 1, "red", 10))
    plate = next(iter(engine.plates.values()))
    deadline = plate.pending_until
    engine.tick(deadline)
    assert plate.s == engine.map.cameras["cam_a"].span[0]
    assert is_plate_visible(plate, deadline, 2)


@pytest.mark.parametrize(
    ("terminal", "event_time"),
    [("exit", 10.25), ("exit", 11.25), ("track_lost", 11.25)],
)
def test_turn_motion_keeps_speed_and_gid(terminal, event_time):
    track_map = _map()
    cam = track_map.cameras["cam_a"]
    cam.turn_point_s = 0.25
    engine = FusionEngine(Config(), track_map)
    engine.on_event(event("cam_a", "entry", 1, "red", 10))
    gid = engine._binding[("cam_a", 1)]
    plate = engine.plates[gid]
    plate.pending_until = 0.0
    plate.motion_held = False  # Model a confirmed arrival from the previous camera.
    speed = (cam.span[1] - cam.span[0]) / plate.motion_duration_s
    engine.tick(event_time)
    start = min(cam.turn_point_s, cam.span[0] + (event_time - 10) * speed)
    assert plate.s == pytest.approx(start)
    engine.on_event(event("cam_a", terminal, 1, "red", event_time))
    later = event_time + 0.5
    engine.tick(later)
    if terminal == "track_lost":
        assert plate.s == cam.turn_point_s
        assert not is_plate_visible(plate, later, 2)
    else:
        assert plate.s == pytest.approx(start + 0.5 * speed)
        assert is_plate_visible(plate, later, 2)
    engine.on_event(event("cam_b", "entry", 2, "red", 12))
    assert engine._binding[("cam_b", 2)] == gid
