"""Every fusion decision lands in `engine.trace`, so a pickup can be explained afterwards."""

from fusion_fixtures import event, three_camera_map
from hcdmap_server.config import Config
from hcdmap_server.fusion.engine import FusionEngine
from hcdmap_server.fusion.pickup import decision_record, detect


def _kinds(engine) -> list[str]:
    return [item["kind"] for item in engine.trace]


def test_a_billed_plate_leaves_its_whole_path_in_the_trace():
    engine = FusionEngine(Config(), three_camera_map())
    engine.on_event(event("cam_c", "entry", 90, "red", -20.0))
    engine.on_event(event("cam_c", "exit", 90, "red", -17.0))
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    engine.on_event(event("cam_a", "update", 1, "orange", 0.3))
    engine.on_event(event("cam_a", "entry", 2, "orange", 0.5))  # split Pi ID
    engine.on_event(event("cam_a", "exit", 1, "orange", 3.0))
    engine.on_event(event("cam_a", "exit", 2, "orange", 3.2))
    [departure] = engine.tick(28.1)
    pickup = detect(departure, engine.map, camera_states={}, coldstart_done=False)
    engine.trace.append(decision_record(departure, pickup, engine.map))

    assert _kinds(engine) == [
        "restart", "new", "left", "handoff", "class_changed", "twin", "left", "decided"
    ]
    gid = engine.trace[1]["gid"]
    assert {item["gid"] for item in list(engine.trace)[1:]} == {gid}
    handoff = engine.trace[3]
    assert (handoff["from_camera"], handoff["camera_id"], handoff["travel_s"]) == (
        "cam_c", "cam_a", 20.0
    )
    assert engine.trace[4]["from_class"] == "red"
    assert engine.trace[6]["waiting_for"] == ["cam_b", "cam_c"]
    decided = engine.trace[-1]
    assert (decided["billed"], decided["table_id"]) == (True, "TA")


def test_a_plate_only_one_camera_saw_is_recorded_as_not_billed():
    engine = FusionEngine(Config(), three_camera_map())
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    [departure] = engine.tick(60.0)
    pickup = detect(departure, engine.map, camera_states={}, coldstart_done=False)
    record = decision_record(departure, pickup, engine.map)

    assert pickup is None
    assert (record["billed"], record["reason"]) == (False, "unconfirmed")
