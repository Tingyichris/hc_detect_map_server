"""One identity per plate: handoffs, a missed camera, split Pi IDs, and when a pickup is decided."""

from fusion_fixtures import event, lost, three_camera_map
from hcdmap_server.config import Config
from hcdmap_server.fusion.engine import FusionEngine
from hcdmap_server.fusion.pickup import detect


def _engine() -> FusionEngine:
    return FusionEngine(Config(), three_camera_map())


def _gid(engine, camera_id, plate_id):
    return engine._binding[(camera_id, plate_id)]


def _confirmed_at_a(engine, plate_class="red") -> str:
    """A plate handed from cam_c to cam_a (c>a window 16-24 s), entering cam_a at 0 s."""
    engine.on_event(event("cam_c", "entry", 90, plate_class, -20.0))
    engine.on_event(event("cam_c", "exit", 90, plate_class, -17.0))
    engine.on_event(event("cam_a", "entry", 1, plate_class, 0.0))
    gid = _gid(engine, "cam_a", 1)
    assert engine.plates[gid].confirmed
    return gid


def test_plate_keeps_one_gid_around_the_belt_and_is_never_billed():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    gid = _gid(engine, "cam_a", 1)
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    engine.on_event(event("cam_b", "entry", 7, "red", 10.0))
    assert _gid(engine, "cam_b", 7) == gid
    engine.on_event(event("cam_b", "exit", 7, "red", 13.0))
    engine.on_event(event("cam_c", "entry", 4, "red", 20.0))

    assert _gid(engine, "cam_c", 4) == gid
    assert list(engine.plates) == [gid]
    assert engine.tick(200.0) == []  # still held by cam_c


def test_plate_missing_at_the_next_two_cameras_is_billed_to_the_last_table():
    engine = _engine()
    _confirmed_at_a(engine)
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))

    assert engine.tick(27.9) == []  # deadline: 0 + 14 (a>b) + 14 (b>c)
    [departure] = engine.tick(28.1)
    pickup = detect(departure, engine.map, camera_states={}, coldstart_done=False)

    assert (departure.camera_id, departure.next_camera_id) == ("cam_a", "cam_b")
    assert (pickup.table_id, pickup.method, pickup.ts) == ("TA", "conservation", 3.0)
    assert engine.plates == {}


def test_a_plate_the_next_camera_missed_continues_at_the_one_after():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    gid = _gid(engine, "cam_a", 1)
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    engine.on_event(event("cam_c", "entry", 4, "red", 20.0))

    assert _gid(engine, "cam_c", 4) == gid
    assert engine.tick(60.0) == []


def test_taken_in_view_is_billed_to_that_camera_not_the_previous_one():
    engine = _engine()
    _confirmed_at_a(engine)
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    engine.on_event(event("cam_b", "entry", 7, "red", 10.0))
    engine.on_event(lost("cam_b", 7, "red", 13.3, last_seen_at=11.0))

    [departure] = engine.tick(10.0 + 14 + 24 + 0.1)  # b>c then c>a windows
    pickup = detect(departure, engine.map, camera_states={}, coldstart_done=False)
    assert (departure.camera_id, departure.left_by, pickup.table_id) == (
        "cam_b",
        "track_lost",
        "TB",
    )


def test_new_pi_id_after_track_lost_reacquires_the_same_plate():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    gid = _gid(engine, "cam_a", 1)
    engine.on_event(lost("cam_a", 1, "red", 3.3, last_seen_at=1.0))
    engine.on_event(event("cam_a", "entry", 2, "red", 4.0))

    assert _gid(engine, "cam_a", 2) == gid
    assert engine.plates[gid].last_entry_at == 0.0  # same pass: keeps the first entry time
    engine.on_event(event("cam_a", "exit", 2, "red", 6.0))
    engine.on_event(event("cam_b", "entry", 7, "red", 10.0))
    assert _gid(engine, "cam_b", 7) == gid and len(engine.plates) == 1


def test_new_pi_id_before_track_lost_is_merged_when_the_old_track_is_lost():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    gid = _gid(engine, "cam_a", 1)
    engine.on_event(event("cam_a", "entry", 2, "red", 2.0))  # Pi lost #1 at 1.8 s
    assert len(engine.plates) == 2

    engine.on_event(lost("cam_a", 1, "red", 4.1, last_seen_at=1.8))

    assert list(engine.plates) == [gid] and _gid(engine, "cam_a", 2) == gid
    assert engine.plates[gid].held and engine.plates[gid].pending_until == 0.0


def test_two_plates_seen_together_are_not_merged_when_the_old_track_is_lost():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    engine.on_event(event("cam_a", "entry", 2, "red", 2.5))  # both visible until 4.0 s
    engine.on_event(lost("cam_a", 1, "red", 6.3, last_seen_at=4.0))
    assert len(engine.plates) == 2


def test_a_detection_only_one_camera_saw_is_never_billed():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))  # e.g. a reflection
    engine.on_event(lost("cam_a", 1, "red", 3.3, last_seen_at=1.0))

    [departure] = engine.tick(60.0)
    assert not departure.confirmed
    assert detect(departure, engine.map, camera_states={}, coldstart_done=False) is None
    assert engine.counters["unconfirmed_departure"] == 1


def test_a_second_pi_id_right_after_an_entry_is_the_same_plate():
    engine = _engine()
    gid = _confirmed_at_a(engine)
    upstream_twin = engine.plates[gid]
    # Another plate from cam_c that a fast duplicate must not steal.
    engine.on_event(event("cam_c", "entry", 91, "red", -18.0))
    engine.on_event(event("cam_c", "exit", 91, "red", -15.0))

    engine.on_event(event("cam_a", "entry", 2, "green", 0.4))  # same plate, second Pi ID
    assert _gid(engine, "cam_a", 2) == gid and engine.counters["twin"] == 1
    assert len(engine.plates) == 2

    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    assert upstream_twin.held  # still tracked as Pi ID 2
    engine.on_event(event("cam_a", "exit", 2, "red", 3.4))
    assert not upstream_twin.held and upstream_twin.left_at == 3.4
    engine.on_event(event("cam_b", "entry", 7, "red", 10.4))
    assert _gid(engine, "cam_b", 7) == gid


def test_a_duplicate_that_continues_downstream_carries_the_identity():
    engine = _engine()
    gid = _confirmed_at_a(engine)
    engine.on_event(event("cam_a", "entry", 2, "red", 2.0))  # split later than a twin
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    engine.on_event(event("cam_a", "exit", 2, "red", 5.0))
    engine.on_event(event("cam_b", "entry", 7, "red", 12.0))  # the duplicate took the handoff
    duplicate = _gid(engine, "cam_b", 7)
    assert duplicate != gid

    assert engine.tick(28.1) == []
    assert list(engine.plates) == [gid] and _gid(engine, "cam_b", 7) == gid


def test_unknown_colour_does_not_break_the_chain():
    engine = _engine()
    gid = _confirmed_at_a(engine)
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    engine.on_event(event("cam_b", "entry", 7, "unknown", 10.0))
    assert _gid(engine, "cam_b", 7) == gid and engine.plates[gid].plate_class == "red"


def test_late_arrival_after_a_belt_slowdown_is_merged_not_billed():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    gid = _gid(engine, "cam_a", 1)
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    engine.on_event(event("cam_b", "entry", 7, "red", 20.0))  # outside a>b window (6, 14)
    assert len(engine.plates) == 2

    assert engine.tick(28.1) == []
    assert list(engine.plates) == [gid] and _gid(engine, "cam_b", 7) == gid


def test_different_class_is_a_different_plate():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    engine.on_event(event("cam_b", "entry", 7, "green", 10.0))

    [departure] = engine.tick(28.1)
    assert departure.plate_class == "red"


def test_turn_segment_forgets_a_missing_plate_without_billing():
    track_map = three_camera_map()
    track_map.segments[0].handoff_only = True  # cam_a > cam_b
    engine = FusionEngine(Config(), track_map)
    _confirmed_at_a(engine)
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))

    [departure] = engine.tick(28.1)
    assert detect(departure, track_map, camera_states={}, coldstart_done=False) is None
    assert engine.plates == {}


def test_blind_next_camera_marks_the_pickup_occluded():
    engine = _engine()
    _confirmed_at_a(engine)
    engine.on_event(event("cam_a", "exit", 1, "red", 3.0))
    [departure] = engine.tick(28.1)
    pickup = detect(
        departure, engine.map, camera_states={"cam_b": "degraded"}, coldstart_done=False
    )
    assert (pickup.method, pickup.table_id, pickup.integrity) == (
        "occluded_suspect",
        "TB",
        "degraded",
    )


def test_learned_travel_time_comes_from_entry_to_entry():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    engine.on_event(event("cam_a", "exit", 1, "red", 5.0))
    engine.on_event(event("cam_b", "entry", 7, "red", 9.0))
    assert list(engine.travel.get("cam_a", "cam_b")._samples) == [9.0]


def test_a_reused_pi_plate_id_releases_the_old_plate():
    engine = _engine()
    engine.on_event(event("cam_a", "entry", 1, "red", 0.0))
    old = _gid(engine, "cam_a", 1)
    engine.on_event(event("cam_a", "entry", 1, "green", 100.0))  # Pi restarted

    assert _gid(engine, "cam_a", 1) != old
    assert not engine.plates[old].held and engine.plates[old].plate_class == "red"
