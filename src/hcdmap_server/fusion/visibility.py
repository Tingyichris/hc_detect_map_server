"""Live-map visibility rules, independent of handoff retention."""

from .engine import Plate


def is_plate_visible(plate: Plate, now: float, arrival_grace_s: float) -> bool:
    if plate.status == "lost" or plate.pending_until > now:
        return False
    if plate.status != "predicted" or plate.seen_by:
        return True
    if plate.motion_held or plate.turn_progress is not None:
        return False
    arrival = plate.motion_started_at + plate.motion_duration_s
    return now < arrival + max(0.0, arrival_grace_s)
