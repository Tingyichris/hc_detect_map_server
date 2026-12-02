"""One plate on the belt: its single identity (`gid`), which camera holds or last held it, and
the dashboard motion used to animate it between camera checkpoints."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..map.geometry import TrackGeometry


@dataclass(slots=True)
class Plate:
    gid: str
    plate_class: str
    s: float  # normalised arc-length shown on the dashboard
    last_ts: float
    status: str = "tracked"  # tracked | predicted | suspected | lost
    # Cameras currently holding the plate: camera_id -> (Pi plate_id, entry ts).
    seen_by: dict[str, tuple[int, float]] = field(default_factory=dict)
    confidence: float = 1.0
    color: str = "#8892a6"
    # -- identity along the belt ----------------------------------------------------
    last_cam: str = ""  # the furthest camera that has entered this plate
    last_entry_at: float = 0.0  # entry time at `last_cam`; travel times are entry-to-entry
    left_at: float | None = None  # `last_cam` released the plate (exit / track_lost / catch)
    left_by: str = ""  # exit | track_lost | catch
    lost_seen_at: float = 0.0  # track_lost: when `last_cam` last detected the plate
    born_cam: str = ""  # camera that created this gid without an upstream match
    born_at: float = 0.0
    orphan: bool = False  # created unmatched and never claimed by an older gid
    confirmed: bool = False  # handed over between two cameras: a real plate, billable
    # -- dashboard motion -------------------------------------------------------------
    motion_start_s: float = 0.0
    motion_target_s: float = 0.0
    motion_started_at: float = 0.0
    motion_duration_s: float = 1.0
    pending_until: float = 0.0  # unmatched entry: hidden while a handoff may still claim it
    motion_held: bool = False
    turn_progress: float | None = None

    @property
    def held(self) -> bool:
        return bool(self.seen_by)


def absorb(plate: Plate, orphan: Plate, *, unknown_class: str) -> None:
    """`orphan` was `plate` under another Pi ID: keep the older gid, take the newer sightings."""
    plate.seen_by.update(orphan.seen_by)
    if plate.plate_class == unknown_class:
        plate.plate_class, plate.color = orphan.plate_class, orphan.color
    plate.last_ts = max(plate.last_ts, orphan.last_ts)
    plate.status, plate.pending_until = orphan.status, 0.0
    plate.left_at, plate.left_by = orphan.left_at, orphan.left_by
    plate.confirmed = plate.confirmed or orphan.confirmed
    plate.lost_seen_at = orphan.lost_seen_at
    if orphan.last_cam != plate.last_cam:  # the orphan already moved on: take its place
        plate.last_cam, plate.last_entry_at = orphan.last_cam, orphan.last_entry_at
        for name in (
            "s",
            "motion_start_s",
            "motion_target_s",
            "motion_started_at",
            "motion_duration_s",
            "motion_held",
            "turn_progress",
        ):
            setattr(plate, name, getattr(orphan, name))


def start_motion(
    plate: Plate,
    geom: TrackGeometry,
    start_s: float,
    target_s: float,
    now: float,
    duration_s: float,
) -> None:
    """Animate from start_s to target_s, continuing from the position already shown."""
    # Restarting from the segment boundary would make the dashboard visibly pause and jump
    # when an out-of-order camera event advances the plate to the next segment.
    if not plate.motion_held and plate.motion_started_at > 0 and now >= plate.motion_started_at:
        start_s = shown_position(plate, geom, now)
    plate.s = start_s
    plate.motion_start_s = start_s
    plate.motion_target_s = target_s
    plate.motion_started_at = now
    plate.motion_duration_s = max(0.5, duration_s)
    plate.motion_held = False
    plate.turn_progress = None


def start_camera_motion(
    plate: Plate,
    geom: TrackGeometry,
    span: tuple[float, float],
    turn_point_s: float | None,
    entry_at: float,
    duration_s: float,
) -> None:
    """Move the plate across a camera's segment; a turn camera stops it at the turn point."""
    held = bool(plate.pending_until)
    if held:
        plate.motion_held = True
    start_motion(plate, geom, span[0], span[1], entry_at, duration_s)
    plate.motion_held = held
    if turn_point_s is not None:
        gap = geom.forward_gap(*span)
        if gap > 0:
            plate.turn_progress = min(1.0, geom.forward_gap(span[0], turn_point_s) / gap)


def release_turn_hold(plate: Plate, now: float) -> None:
    """A turn camera saw the plate leave: resume motion past the turn point at the same speed."""
    plate.pending_until = 0.0
    if plate.motion_held:
        plate.motion_started_at = now
    elif plate.turn_progress is not None:
        turn_at = plate.motion_started_at + plate.turn_progress * plate.motion_duration_s
        plate.motion_started_at += max(0.0, now - turn_at)
    plate.motion_held = False
    plate.turn_progress = None


def shown_position(plate: Plate, geom: TrackGeometry, now: float) -> float:
    progress = min(
        plate.turn_progress if plate.turn_progress is not None else 1.0,
        max(0.0, (now - plate.motion_started_at) / plate.motion_duration_s),
    )
    gap = geom.forward_gap(plate.motion_start_s, plate.motion_target_s)
    return (plate.motion_start_s + gap * progress) % 1.0
