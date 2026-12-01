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
