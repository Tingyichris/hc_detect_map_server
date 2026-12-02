"""Which existing plate a camera event belongs to. Pure selection: the engine applies it.

All times are entry-to-entry: an `entry` is the one event every camera reports promptly
(`exit` and `track_lost` arrive only after the Pi's disappearance confirmation delay).
"""

from __future__ import annotations

from collections.abc import Iterable

from ..mqtt.schema import PlateEvent
from .plate import Plate

UNKNOWN_CLASS = "unknown"
# One leg of a handoff: (lowest, highest, expected) entry-to-entry seconds.
Window = tuple[float, float, float]


def same_class(first: str, second: str) -> bool:
    """A camera that could not read the colour does not contradict one that could."""
    return first == second or UNKNOWN_CLASS in (first, second)


def match_upstream(
    plates: Iterable[Plate],
    camera_id: str,
    plate_class: str,
    ts: float,
    upstream: str,
    skip: str | None,
    windows: list[Window],
) -> tuple[str, bool] | None:
    """The plate this entry continues, as (gid, direct): the upstream camera's plate whose
    travel time fits best. A plate two cameras back (`skip`, the camera between missed it)
    also qualifies; it costs more, so a direct candidate always wins.

    `windows[0]` is upstream -> camera_id; `windows[1]`, when `skip` is set, skip -> upstream.
    """
    lo, hi, expected = windows[0]
    candidates: list[tuple[float, float, str, bool]] = []
    for plate in plates:
        if not same_class(plate.plate_class, plate_class) or camera_id in plate.seen_by:
            continue
        travel_s = ts - plate.last_entry_at
        if plate.last_cam == upstream and lo <= travel_s <= hi:
            candidates.append((abs(travel_s - expected), plate.last_entry_at, plate.gid, True))
        elif skip is not None and plate.last_cam == skip and plate.left_at is not None:
            skip_lo, skip_hi, skip_expected = windows[1]
            if lo + skip_lo <= travel_s <= hi + skip_hi:
                cost = hi + abs(travel_s - expected - skip_expected)
                candidates.append((cost, plate.last_entry_at, plate.gid, False))
    if not candidates:
        return None
    _cost, _entered, gid, direct = min(candidates)
    return gid, direct


def twin(plates: Iterable[Plate], camera_id: str, ts: float, window_s: float) -> str | None:
    """The plate that entered this camera within `window_s` of this entry, if any.

    Consecutive real plates are at least ~2.5 s apart; a second entry sooner than that is
    the same plate under another Pi ID (the Pi split its track), whatever class it reads."""
    candidates = [
        (abs(ts - plate.last_entry_at), plate.gid)
        for plate in plates
        if plate.last_cam == camera_id and abs(ts - plate.last_entry_at) <= window_s
    ]
    return min(candidates)[1] if candidates else None


def reacquire(
    plates: Iterable[Plate],
    camera_id: str,
    ev: PlateEvent,
    window_s: float,
) -> str | None:
    """A plate this camera reported `track_lost` moments ago, now under a new Pi ID."""
    candidates = [
        (ev.ts - plate.left_at, plate.gid)
        for plate in plates
        if plate.last_cam == camera_id
        and plate.left_by == "track_lost"
        and not plate.held
        and plate.left_at is not None
        and 0 <= ev.ts - plate.left_at <= window_s
        and same_class(plate.plate_class, ev.plate_class)
    ]
    return min(candidates)[1] if candidates else None


def pick_orphan(
    plates: Iterable[Plate],
    plate: Plate,
    cameras: set[str],
    since: float,
    until: float,
) -> str | None:
    """The earliest same-class orphan born at one of `cameras` within [since, until]."""
    candidates = [
        (orphan.born_at, orphan.gid)
        for orphan in plates
        if orphan is not plate
        and orphan.orphan
        and orphan.born_cam in cameras
        and since <= orphan.born_at <= until
        and same_class(orphan.plate_class, plate.plate_class)
    ]
    return min(candidates)[1] if candidates else None
