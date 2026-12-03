"""One identity per plate: the map and the bill both follow the same `gid`.

A camera `entry` either continues a plate that the upstream camera (or, when one camera
missed it, the camera before that) had, re-acquires a plate this camera just lost, or creates
a provisional `orphan` gid. Only a plate handed over between two cameras is `confirmed`: a
detection one camera alone saw (a reflection, a split Pi ID) never bills.

A plate is decided once no camera holds it and it is overdue at the next two cameras. An
orphan of the same class that appeared at its camera during the same pass, or downstream
after it, is the same plate under another Pi ID: it is merged and nothing is billed.
Otherwise `tick` returns a `Departure`: the plate left after the last camera that had it.

Every decision is appended to `trace` (drained by the main loop into the system log) so a
pickup can be explained afterwards: which Pi IDs became which gid, and why.
"""

from __future__ import annotations

import itertools
import logging
import time
from collections import Counter, OrderedDict, deque

from ..config import Config
from ..map.model import TrackMap
from ..mqtt.schema import PlateEvent
from . import matching
from .matching import UNKNOWN_CLASS
from .plate import Plate, absorb, release_turn_hold, shown_position, start_camera_motion
from .results import Departure, TrackLost
from .travel_time import TravelTimeModel

log = logging.getLogger(__name__)
TRACK_LOST_MEMORY = 4096
TRACE_MEMORY = 20000  # decisions waiting for the main loop to ship them
# A new Pi ID that starts at most this long before the old one's last detection is a new
# track of the same plate (Pi and server clocks differ by network latency only).
FRAGMENT_CLOCK_SLACK_S = 0.5


class FusionEngine:
    def __init__(self, cfg: Config, track_map: TrackMap) -> None:
        self.cfg = cfg
        self.map = track_map
        self.travel = self._seeded_travel(track_map)
        self.plates: dict[str, Plate] = {}
        self._gid_counter = itertools.count(1)
        self._binding: dict[tuple[str, int], str] = {}  # (camera_id, Pi plate_id) -> gid
        self._track_lost_seen: OrderedDict[tuple, None] = OrderedDict()
        # merged / reacquired / twin / skipped_camera / unconfirmed_departure: logs and replay.
        self.counters: Counter[str] = Counter()
        self.trace: deque[dict] = deque(maxlen=TRACE_MEMORY)
        self.record(
            "restart", None, None, time.time(), reason="start", map_version=track_map.version
        )

    def record(
        self, kind: str, gid: str | None, camera_id: str | None, ts: float, **detail
    ) -> None:
        """One fusion decision for the system log (see backend `logs/fusion.py`)."""
        self.trace.append({"ts": ts, "kind": kind, "gid": gid, "camera_id": camera_id, **detail})

    @staticmethod
    def _seen(ev: PlateEvent) -> dict:
        return {"source": ev.source_id or "", "plate_id": ev.plate_id, "class": ev.plate_class}

    @staticmethod
    def _seeded_travel(track_map: TrackMap) -> TravelTimeModel:
        travel = TravelTimeModel()
        travel.seed_from_map(
            [
                (s.upstream_id, s.downstream_id, track_map.geom.forward_gap(s.s0, s.s1))
                for s in track_map.segments
            ],
            track_map.approx_loop_seconds,
        )
        return travel

    def reset_live_state(self) -> None:
        """Clear ephemeral tracking state while preserving map and learned travel times."""
        self.plates.clear()
        self._binding.clear()
        self._track_lost_seen.clear()
        self.record("restart", None, None, time.time(), reason="reset")

    def update_map(self, track_map: TrackMap) -> None:
        """Hot-reload map geometry without discarding live plate identity/state."""
        edges = {f"{s.upstream_id}>{s.downstream_id}" for s in track_map.segments}
        travel = self._seeded_travel(track_map)
        travel.restore({k: v for k, v in self.travel.snapshot().items() if k in edges})
        if track_map.version != self.map.version:  # the retained signal repeats on reconnect
            self.record("map", None, None, time.time(), map_version=track_map.version)
        self.map, self.travel = track_map, travel
        cameras = set(track_map.cameras)
        self._binding = {
            k: g for k, g in self._binding.items() if k[0] in cameras and g in self.plates
        }
        for gid, plate in list(self.plates.items()):
            plate.s %= 1.0
            plate.seen_by = {c: v for c, v in plate.seen_by.items() if c in cameras}
            if plate.last_cam not in cameras and not plate.held:
                self._forget(gid)

    # -- topology ---------------------------------------------------------------------
    def _next_camera(self, camera_id: str | None) -> str | None:
        return next(
            (s.downstream_id for s in self.map.segments if s.upstream_id == camera_id), None
        )

    def _upstream_camera(self, camera_id: str | None) -> str | None:
        return next(
            (s.upstream_id for s in self.map.segments if s.downstream_id == camera_id), None
        )

    def _window(self, upstream_id: str, downstream_id: str) -> tuple[float, float]:
        return self.travel.get(upstream_id, downstream_id).match_window(
            self.cfg.fusion.match_window_s
        )

    # -- ingest -------------------------------------------------------------------------
    def on_event(self, ev: PlateEvent) -> TrackLost | None:
        """Apply one camera event; a first-seen `track_lost` is returned for anomaly reporting."""
        cam = self.map.cameras.get(ev.camera_id)
        if cam is None:
            log.warning(
                "event from unknown camera %s (not in map v%d)", ev.camera_id, self.map.version
            )
            return None
        if ev.event == "track_lost":
            return self._on_track_lost(ev)
        if ev.event == "entry":
            self._on_entry(ev, cam)
        elif ev.event in ("exit", "catch"):
            plate = self._release(ev, ev.event)
            if plate is not None and ev.event == "catch":
                plate.s, plate.status = cam.counting_s, "lost"
            elif plate is not None and cam.turn_point_s is not None and not plate.held:
                release_turn_hold(plate, ev.ts)
        else:
            plate = self.plates.get(self._binding.get((ev.camera_id, ev.plate_id), ""))
            if plate is not None and ev.event == "update":
                self._set_class(plate, ev)
            elif plate is not None and ev.event == "catch_suspected":
                plate.status = "suspected"
            elif plate is not None and ev.event == "catch_revoked":
                plate.status = "tracked" if plate.held else "predicted"
        return None

    def _on_entry(self, ev: PlateEvent, cam) -> None:
        stale = self.plates.get(self._binding.get((cam.id, ev.plate_id), ""))
        if stale is not None:
            # The Pi restarted and reused this Plate ID: the old track ended unreported.
            self._release(ev.model_copy(update={"plate_class": stale.plate_class}), "exit")
        twin = matching.twin(self.plates.values(), cam.id, ev.ts, self.cfg.fusion.twin_window_s)
        if twin is not None:
            # A second Pi ID for the plate that just entered: physically no two plates are
            # this close, so it must not take another plate's identity from upstream.
            self._binding[(cam.id, ev.plate_id)] = twin
            self.counters["twin"] += 1
            gap_s = round(ev.ts - self.plates[twin].last_entry_at, 2)
            self.record("twin", twin, cam.id, ev.ts, gap_s=gap_s, **self._seen(ev))
            return
        gid = self._match_upstream(ev, cam.id)
        if gid is None:
            gid = matching.reacquire(
                self.plates.values(), cam.id, ev, self.cfg.fusion.reacquire_window_s
            )
            if gid is not None:
                self.counters["reacquired"] += 1
                gap_s = round(ev.ts - (self.plates[gid].left_at or ev.ts), 2)
                self.record("reacquire", gid, cam.id, ev.ts, gap_s=gap_s, **self._seen(ev))
        if gid is not None:
            self._arrive(self.plates[gid], cam, ev)
            return
        pending_until = 0.0
        upstream_id = self._upstream_camera(cam.id)
        if upstream_id is not None:
            # Hidden while a late upstream handoff or a merge may still claim this gid.
            window = self.cfg.fusion.match_window_s
            travel_s = self.travel.get(upstream_id, cam.id).estimate()
            pending_until = ev.ts + max(window * 5, travel_s + window)
        gid = f"p_{next(self._gid_counter):06d}"
        plate = Plate(
            gid=gid,
            plate_class=ev.plate_class,
            s=cam.span[0],
            last_ts=ev.ts,
            color=ev.color,
            seen_by={cam.id: (ev.plate_id, ev.ts)},
            last_cam=cam.id,
            last_entry_at=ev.ts,
            born_cam=cam.id,
            born_at=ev.ts,
            orphan=True,
            pending_until=pending_until,
        )
        self.plates[gid] = plate
        self._binding[(cam.id, ev.plate_id)] = gid
        self.record("new", gid, cam.id, ev.ts, **self._seen(ev))
        start_camera_motion(
            plate, self.map.geom, cam.span, cam.turn_point_s, ev.ts, self._motion_seconds(cam.id)
        )

    def _match_upstream(self, ev: PlateEvent, camera_id: str) -> str | None:
        upstream = self._upstream_camera(camera_id)
        if upstream is None:
            return None
        skip = self._upstream_camera(upstream)
        skip = None if skip == camera_id else skip  # a two-camera loop has no camera to skip
        legs = [(upstream, camera_id)] + ([(skip, upstream)] if skip is not None else [])
        windows = [(*self._window(a, b), self.travel.get(a, b).estimate()) for a, b in legs]
        match = matching.match_upstream(
            self.plates.values(), camera_id, ev.plate_class, ev.ts, upstream, skip, windows
        )
        if match is None:
            return None
        gid, direct = match
        plate = self.plates[gid]
        travel_s = ev.ts - plate.last_entry_at
        expected_s = windows[0][2] + (0.0 if direct else windows[1][2])
        if direct:
            self.travel.get(upstream, camera_id).observe(travel_s)
        else:
            self.counters["skipped_camera"] += 1
        self.record(
            "handoff", gid, camera_id, ev.ts, from_camera=plate.last_cam,
            skipped=None if direct else upstream, travel_s=round(travel_s, 2),
            expected_s=round(expected_s, 2), **self._seen(ev),
        )
        plate.confirmed = True
        return gid

    def _arrive(self, plate: Plate, cam, ev: PlateEvent) -> None:
        plate.seen_by[cam.id] = (ev.plate_id, ev.ts)
        self._binding[(cam.id, ev.plate_id)] = plate.gid
        self._set_class(plate, ev)
        plate.last_ts = max(plate.last_ts, ev.ts)
        plate.status, plate.pending_until = "tracked", 0.0
        plate.left_at, plate.left_by = None, ""
        if plate.last_cam != cam.id:  # a re-acquire keeps the entry time and motion
            plate.last_cam, plate.last_entry_at = cam.id, ev.ts
            start_camera_motion(
                plate,
                self.map.geom,
                cam.span,
                cam.turn_point_s,
                ev.ts,
                self._motion_seconds(cam.id),
            )

    def _set_class(self, plate: Plate, ev: PlateEvent) -> None:
        if ev.plate_class != UNKNOWN_CLASS or plate.plate_class == UNKNOWN_CLASS:
            if UNKNOWN_CLASS not in (plate.plate_class, ev.plate_class) and (
                plate.plate_class != ev.plate_class
            ):
                self.record(
                    "class_changed", plate.gid, ev.camera_id, ev.ts,
                    from_class=plate.plate_class, **self._seen(ev),
                )
            plate.plate_class, plate.color = ev.plate_class, ev.color

    def _motion_seconds(self, camera_id: str) -> float:
        downstream = self._next_camera(camera_id)
        if downstream is not None:
            return self.travel.get(camera_id, downstream).estimate()
        return self.map.approx_loop_seconds or 120.0

    def _release(self, ev: PlateEvent, left_by: str) -> Plate | None:
        """The camera no longer holds the plate. Only its furthest camera starts the clock."""
        plate = self.plates.get(self._binding.pop((ev.camera_id, ev.plate_id), ""))
        if plate is None:
            return None
        plate.last_ts = max(plate.last_ts, ev.ts)
        twin = next(
            (
                key
                for key, gid in self._binding.items()
                if gid == plate.gid and key[0] == ev.camera_id
            ),
            None,
        )
        if twin is not None:  # the camera still tracks this plate under its other Pi ID
            plate.seen_by[ev.camera_id] = (twin[1], ev.ts)
            return plate
        plate.seen_by.pop(ev.camera_id, None)
        if plate.plate_class == UNKNOWN_CLASS:  # matching uses the class read at entry
            self._set_class(plate, ev)
        if plate.last_cam == ev.camera_id:
            plate.left_at, plate.left_by = ev.ts, left_by
            nxt = self._next_camera(plate.last_cam)
            waiting_for = [c for c in (nxt, self._next_camera(nxt)) if c and c != plate.last_cam]
            self.record(
                "left", plate.gid, ev.camera_id, ev.ts, left_by=left_by,
                waiting_for=waiting_for, wait_s=round(self._deadline(plate) - ev.ts, 1),
                **self._seen(ev),
            )
        if not plate.held and plate.status in ("tracked", "suspected"):
            plate.status = "predicted"
        return plate

    def _on_track_lost(self, ev: PlateEvent) -> TrackLost | None:
        """The Pi gave up a track mid-view: release it like an exit. If this camera already
        started a new Pi ID for the same plate (an orphan that began after the last
        detection), merge it now. A pickup is decided later, like any other departure."""
        key = (ev.source_id or ev.camera_id, ev.plate_id, ev.last_seen_at)
        if key in self._track_lost_seen:
            return None
        self._track_lost_seen[key] = None
        while len(self._track_lost_seen) > TRACK_LOST_MEMORY:
            self._track_lost_seen.popitem(last=False)

        plate = self._release(ev, "track_lost")
        if plate is not None and plate.last_cam == ev.camera_id:
            plate.lost_seen_at = (
                ev.last_seen_at
                if ev.last_seen_at is not None
                else ev.ts - (ev.missing_seconds or 0.0)
            )
            self._claim_fragment(plate, ev.ts)
        return TrackLost(
            camera_id=ev.camera_id,
            source_id=ev.source_id or ev.camera_id,
            plate_id=ev.plate_id,
            gid=plate.gid if plate else None,
            plate_class=ev.plate_class,
            reason=ev.reason or "unknown",
            missing_seconds=ev.missing_seconds,
            last_progress=ev.last_progress,
            last_seen_at=ev.last_seen_at,
            downstream_tracked=bool(plate and plate.held),
        )

    # -- merging ------------------------------------------------------------------------
    def _claim_fragment(self, plate: Plate, until: float) -> bool:
        """After `track_lost`, an orphan this camera started once the old track went unseen is
        the same plate under a new Pi ID. One that started earlier coexisted: another plate."""
        return plate.left_by == "track_lost" and self._claim_orphan(
            plate, {plate.last_cam}, plate.lost_seen_at - FRAGMENT_CLOCK_SLACK_S, until, "fragment"
        )

    def _claim_orphan(
        self, plate: Plate, cameras: set[str], since: float, until: float, reason: str
    ) -> bool:
        """Merge the earliest same-class orphan born at `cameras` in [since, until]."""
        orphan_gid = matching.pick_orphan(self.plates.values(), plate, cameras, since, until)
        if orphan_gid is None:
            return False
        orphan = self.plates.pop(orphan_gid)
        self.counters["merged"] += 1
        self.record(
            "merged", plate.gid, orphan.born_cam, until, orphan=orphan_gid, reason=reason,
            orphan_class=orphan.plate_class,
        )
        for key in orphan.seen_by.items():
            self._binding[(key[0], key[1][0])] = plate.gid
        absorb(plate, orphan, unknown_class=UNKNOWN_CLASS)
        return True

    def _forget(self, gid: str) -> None:
        self.plates.pop(gid, None)
        for key in [k for k, bound in self._binding.items() if bound == gid]:
            del self._binding[key]

    # -- periodic tick ------------------------------------------------------------------
    def _deadline(self, plate: Plate) -> float:
        """Latest entry time at the next camera, or at the one after if the next missed it."""
        assert plate.left_at is not None
        deadline = plate.left_at + self.cfg.fusion.match_window_s
        nxt = self._next_camera(plate.last_cam)
        if nxt is None:
            return deadline
        reach = plate.last_entry_at + self._window(plate.last_cam, nxt)[1]
        after = self._next_camera(nxt)
        if after is not None and after != plate.last_cam:
            reach += self._window(nxt, after)[1]
        return max(deadline, reach)

    def tick(self, now: float) -> list[Departure]:
        """Advance shown positions and decide plates that are overdue everywhere downstream."""
        departures: list[Departure] = []
        for gid in list(self.plates):
            plate = self.plates.get(gid)
            if plate is None:  # merged into another plate this tick
                continue
            if plate.pending_until and now >= plate.pending_until:
                plate.pending_until = 0.0
            if plate.status != "lost" and not plate.motion_held:
                plate.s = shown_position(plate, self.map.geom, now)
            if plate.held or plate.left_at is None or now < self._deadline(plate):
                continue
            nxt = self._next_camera(plate.last_cam)
            # Re-detected here under another Pi ID, or arrived late downstream (belt slowed).
            nearby = {plate.last_cam, nxt, self._next_camera(nxt)} - {None}
            since = plate.last_entry_at - self.cfg.fusion.match_window_s
            if self._claim_orphan(plate, nearby, since, now, "late"):
                continue
            self._forget(gid)
            if not plate.confirmed:
                self.counters["unconfirmed_departure"] += 1
            departures.append(
                Departure(
                    gid=gid,
                    plate_class=plate.plate_class,
                    camera_id=plate.last_cam,
                    next_camera_id=nxt,
                    left_at=plate.left_at,
                    left_by=plate.left_by,
                    confirmed=plate.confirmed,
                )
            )
        return departures
