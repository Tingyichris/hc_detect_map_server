"""Shared fixtures for fusion tests: small maps and a PlateEvent builder."""

from hcdmap_server.map.model import TrackMap
from hcdmap_server.mqtt.schema import PlateEvent


def two_camera_map() -> TrackMap:
    """cam_a (T01) and cam_b (T02) on a 4 s loop: each segment seeds a 2 s travel time."""
    return TrackMap.from_dict(
        {
            "version": 1,
            "store_id": "store-001",
            "floorplan": {"image_id": "fp_test", "width_px": 100, "height_px": 100},
            "track": {
                "path_px": [[0, 0], [100, 0], [100, 100], [0, 100]],
                "closed": True,
                "approx_loop_seconds": 4,
            },
            "cameras": [
                {
                    "id": "cam_a",
                    "role": "table",
                    "table_id": "T01",
                    "view_span_px": [[0, 0], [100, 0]],
                    "counting_point_px": [50, 0],
                },
                {
                    "id": "cam_b",
                    "role": "table",
                    "table_id": "T02",
                    "view_span_px": [[100, 100], [0, 100]],
                    "counting_point_px": [50, 100],
                },
            ],
        }
    )


def three_camera_map() -> TrackMap:
    """a -> b -> c on a 40 s loop. Seeded travel: a>b 10 s, b>c 10 s, c>a 20 s.
    Under-sampled match windows: a>b and b>c (6, 14), c>a (16, 24)."""
    cams = [("cam_a", "TA", [50, 0]), ("cam_b", "TB", [100, 50]), ("cam_c", "TC", [50, 100])]
    return TrackMap.from_dict(
        {
            "version": 1,
            "store_id": "store-001",
            "floorplan": {"image_id": "fp_test", "width_px": 100, "height_px": 100},
            "track": {
                "path_px": [[0, 0], [100, 0], [100, 100], [0, 100]],
                "closed": True,
                "approx_loop_seconds": 40,
            },
            "cameras": [
                {
                    "id": cid,
                    "role": "table",
                    "table_id": table,
                    "view_span_px": [point, point],
                    "counting_point_px": point,
                }
                for cid, table, point in cams
            ],
        }
    )


def event(camera_id, kind, plate_id, plate_class, ts, **extra) -> PlateEvent:
    return PlateEvent.model_validate(
        {
            "camera_id": camera_id,
            "event": kind,
            "plate_id": plate_id,
            "class": plate_class,
            "ts": ts,
            **extra,
        }
    )


def lost(camera_id, plate_id, plate_class, ts, last_seen_at) -> PlateEvent:
    return event(
        camera_id,
        "track_lost",
        plate_id,
        plate_class,
        ts,
        reason="reconnect_timeout",
        last_seen_at=last_seen_at,
    )
