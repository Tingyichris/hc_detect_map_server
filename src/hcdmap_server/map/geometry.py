"""Pure track geometry: pixel polyline <-> normalised arc-length s in [0, 1).

The map editor gives us `path_px` (clicked points on the floor-plan image, ordered along
travel direction, optionally closed). The track is the straight-line polyline through those
points, exactly as the editor and dashboard draw it. Everything downstream works in `s`, the
normalised distance travelled along that path. This module is pure and fully unit-tested.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

Point = tuple[float, float]


@dataclass(slots=True)
class TrackGeometry:
    """Immutable arc-length model of the track."""

    fine: list[Point]
    cum: list[float]  # cumulative pixel length at each fine point
    closed: bool

    @property
    def length_px(self) -> float:
        return self.cum[-1]

    @classmethod
    def build(cls, path_px: list[Point], *, closed: bool) -> "TrackGeometry":
        fine = list(path_px)
        if closed and fine[0] != fine[-1]:
            fine = [*fine, fine[0]]
        cum = [0.0]
        for a, b in zip(fine, fine[1:], strict=False):
            cum.append(cum[-1] + math.dist(a, b))
        return cls(fine=fine, cum=cum, closed=closed)

    # --- s <-> pixel -----------------------------------------------------------
    def point_at(self, s: float) -> Point:
        """Pixel coordinate at normalised arc-length s (wraps if closed)."""
        s = s % 1.0 if self.closed else max(0.0, min(1.0, s))
        target = s * self.length_px
        lo, hi = 0, len(self.cum) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if self.cum[mid] < target:
                lo = mid + 1
            else:
                hi = mid
        i = max(1, lo)
        seg = self.cum[i] - self.cum[i - 1] or 1.0
        f = (target - self.cum[i - 1]) / seg
        (x0, y0), (x1, y1) = self.fine[i - 1], self.fine[i]
        return (x0 + f * (x1 - x0), y0 + f * (y1 - y0))

    def project(self, px: Point) -> float:
        """Nearest normalised arc-length s to an arbitrary pixel point."""
        best_s, best_d = 0.0, math.inf
        for i in range(1, len(self.fine)):
            (x0, y0), (x1, y1) = self.fine[i - 1], self.fine[i]
            dx, dy = x1 - x0, y1 - y0
            seg2 = dx * dx + dy * dy or 1.0
            t = max(0.0, min(1.0, ((px[0] - x0) * dx + (px[1] - y0) * dy) / seg2))
            cx, cy = x0 + t * dx, y0 + t * dy
            d = math.hypot(px[0] - cx, px[1] - cy)
            if d < best_d:
                best_d = d
                best_s = (self.cum[i - 1] + t * math.hypot(dx, dy)) / self.length_px
        return best_s

    # --- loop distance -------------------------------------------------------------
    def forward_gap(self, s_from: float, s_to: float) -> float:
        """Normalised distance travelling forward along the belt from s_from to s_to."""
        d = (s_to - s_from) % 1.0 if self.closed else (s_to - s_from)
        return d


def build_segments(counting_s: list[tuple[str, float]]) -> list[tuple[str, str, float, float]]:
    """Order counting lines around the loop -> segments (upstream_id, downstream_id, s0, s1)."""
    ordered = sorted(counting_s, key=lambda kv: kv[1])
    segs: list[tuple[str, str, float, float]] = []
    for i in range(len(ordered)):
        a_id, a_s = ordered[i]
        b_id, b_s = ordered[(i + 1) % len(ordered)]
        segs.append((a_id, b_id, a_s, b_s))
    return segs
