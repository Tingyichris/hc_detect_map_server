from fusion_fixtures import event, two_camera_map
from hcdmap_server.__main__ import _logical_camera, _pickup_body
from hcdmap_server.config import Config
from hcdmap_server.fusion.engine import FusionEngine
from hcdmap_server.fusion.pickup import detect


def test_departure_is_decided_once():
    engine = FusionEngine(Config(), two_camera_map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    engine.on_event(event("cam_a", "exit", 7, "red", 11.0))

    assert engine.tick(15.9) == []  # a>b window (0, 6) after the 10 s entry
    first = engine.tick(16.1)
    assert [(d.gid, d.camera_id, d.next_camera_id) for d in first] == [
        ("p_000001", "cam_a", "cam_b")
    ]
    assert engine.tick(16.5) == []


def test_catch_becomes_offbelt_pickup_body_for_backend():
    cfg = Config()
    engine = FusionEngine(cfg, two_camera_map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    engine.on_event(event("cam_a", "catch", 7, "red", 11.0))

    [departure] = engine.tick(16.1)
    pickup = detect(departure, engine.map, camera_states={}, coldstart_done=False)
    body = _pickup_body(cfg, pickup)

    assert pickup.method == "offbelt_confirmed"
    assert body["event_id"]
    assert body["store_id"] == "store-001"
    assert (body["gid"], body["table_id"], body["camera_id"]) == ("p_000001", "T01", "cam_a")
    assert body["class"] == "red" and "plate_class" not in body
    assert body["ts"] == 11.0 and body["integrity"] == "estimated"


def test_caught_plate_seen_again_downstream_is_not_billed():
    engine = FusionEngine(Config(), two_camera_map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    engine.on_event(event("cam_a", "catch", 7, "red", 11.0))
    engine.on_event(event("cam_b", "entry", 3, "red", 12.0))

    [plate] = engine.plates.values()
    assert plate.status == "tracked" and plate.left_by == ""
    assert engine.tick(16.1) == []


def test_segment_attributes_only_its_upstream_table():
    tm = two_camera_map()
    tables = {(s.upstream_id, s.downstream_id): s.tables for s in tm.segments}
    assert tables == {("cam_a", "cam_b"): ["T01"], ("cam_b", "cam_a"): ["T02"]}

    engine = FusionEngine(Config(), tm)
    engine.on_event(event("cam_b", "entry", 5, "red", 8.0))  # b>a window (0, 6)
    engine.on_event(event("cam_b", "exit", 5, "red", 9.0))
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    engine.on_event(event("cam_a", "exit", 7, "red", 11.0))
    [departure] = engine.tick(16.1)
    pickup = detect(departure, tm, camera_states={}, coldstart_done=False)
    assert (pickup.method, pickup.table_id, pickup.confidence) == ("conservation", "T01", 0.75)


def test_plate_still_in_view_is_never_decided():
    engine = FusionEngine(Config(), two_camera_map())
    engine.on_event(event("cam_a", "entry", 7, "red", 10.0))
    assert engine.tick(10.0 + 1000.0) == []
    assert len(engine.plates) == 1


def test_source_not_placed_on_the_map_is_ignored():
    tm = two_camera_map()
    tm.source_to_camera = {"pi-1/cam-1": "cam_a"}
    engine = FusionEngine(Config(), tm)
    assert _logical_camera(engine, "pi-1/cam-1") == "cam_a"
    # Another Pi's camera with the same short name must not feed cam_a or anything else.
    assert _logical_camera(engine, "pi-2/cam-1") is None
    assert _logical_camera(engine, "cam_a") is None
