"""What the engine reports to the main loop besides live positions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class TrackLost:
    """A camera lost a plate's track without an exit or catch: reported as an anomaly."""

    camera_id: str
    source_id: str
    plate_id: int
    gid: str | None
    plate_class: str
    reason: str
    missing_seconds: float | None
    last_progress: float | None
    last_seen_at: float | None
    downstream_tracked: bool  # another camera already holds the plate


@dataclass(slots=True, frozen=True)
class Departure:
    """A plate left the belt after `camera_id` and never reached the next cameras."""

    gid: str
    plate_class: str
    camera_id: str
    next_camera_id: str | None
    left_at: float
    left_by: str  # exit | track_lost | catch
    confirmed: bool  # seen by two cameras; an unconfirmed plate is never billed
