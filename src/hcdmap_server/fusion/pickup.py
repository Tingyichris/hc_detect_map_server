"""Turn a plate's departure (see `engine.Departure`) into an attributed pickup.

The plate left the belt between the last camera that had it and the next camera, so the
segment starting at that camera holds the table:
  1. offbelt_confirmed - the camera reported `catch` -> that segment's table, high confidence.
  2. occluded_suspect  - that camera or the next one is degraded/offline -> the blind camera's
                         table, low confidence, plus a `camera_occluded` anomaly.
  3. conservation      - it simply never reached the next cameras -> the segment's table.
A plate only one camera ever saw (not `confirmed`) never bills unless that camera reported
`catch`. A turn (handoff-only) segment never bills. A missing plate in a `role: source`
segment is a non-billable `kitchen_removal`.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..map.model import TrackMap
from .results import Departure


@dataclass(slots=True)
class Pickup:
    gid: str
    plate_class: str
    ts: float
    table_id: str | None
    camera_id: str
    confidence: float
    method: str  # offbelt_confirmed | conservation | occluded_suspect
    segment: tuple[str, str]
    kitchen_removal: bool
    integrity: str  # ok | estimated | degraded


def detect(
    departure: Departure,
    track_map: TrackMap,
    *,
    camera_states: dict[str, str],
    coldstart_done: bool,
) -> Pickup | None:
    up_id, dn_id = departure.camera_id, departure.next_camera_id
    seg = next(
        (s for s in track_map.segments if (s.upstream_id, s.downstream_id) == (up_id, dn_id)), None
    )
    if seg is None or seg.handoff_only:
        return None
    if not departure.confirmed and departure.left_by != "catch":
        return None

    up_cam = track_map.cameras[up_id]
    tables = seg.tables or ([up_cam.table_id] if up_cam.table_id else [])
    method, confidence, camera_id, integrity = (
        "conservation",
        0.75 if len(tables) == 1 else 0.5,
        up_id,
        ("ok" if coldstart_done else "estimated"),
    )
    blind = [c for c in (up_id, dn_id) if camera_states.get(c) in ("degraded", "offline")]
    if departure.left_by == "catch":
        method, confidence = "offbelt_confirmed", 0.9
    elif blind and tables:
        camera_id = blind[0]
        tables = [track_map.cameras[camera_id].table_id or tables[0]]
        method, confidence, integrity = "occluded_suspect", 0.45, "degraded"
    if not tables:
        return None
    return Pickup(
        gid=departure.gid,
        plate_class=departure.plate_class,
        ts=departure.left_at,
        table_id=tables[0],
        camera_id=camera_id,
        confidence=confidence,
        method=method,
        segment=(up_id, dn_id),
        kitchen_removal=up_cam.role == "source",
        integrity=integrity,
    )


def decision_record(departure: Departure, pickup: Pickup | None, track_map: TrackMap) -> dict:
    """The fusion-trace entry for a decided plate: billed to which table, or why not."""
    record = {
        "ts": departure.left_at,
        "kind": "decided",
        "gid": departure.gid,
        "camera_id": departure.camera_id,
        "next_camera": departure.next_camera_id,
        "class": departure.plate_class,
        "left_by": departure.left_by,
        "confirmed": departure.confirmed,
    }
    if pickup is not None:
        return {**record, "billed": True, "table_id": pickup.table_id, "method": pickup.method}
    seg = next(
        (
            s
            for s in track_map.segments
            if (s.upstream_id, s.downstream_id) == (departure.camera_id, departure.next_camera_id)
        ),
        None,
    )
    if seg is not None and seg.handoff_only:
        reason = "turn"
    elif not departure.confirmed and departure.left_by != "catch":
        reason = "unconfirmed"
    else:
        reason = "no_table"
    return {**record, "billed": False, "reason": reason}
