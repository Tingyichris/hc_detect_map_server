# Map schema

Produced by the frontend map editor, stored versioned in `backend` (MySQL `maps` table),
fetched by `server` on boot and on every `sushi/<store>/config/map` signal.

```yaml
version: 7                     # assigned by backend on save
store_id: store-001
floorplan:
  image_id: fp_a1b2            # uploaded via POST /api/floorplans
  width_px: 1920
  height_px: 1080

track:
  # Clicked on the floor-plan image, in image pixels, ordered along travel direction.
  # The track is the straight-line polyline through these points (as drawn); arc-length s runs along it.
  path_px:
    - [120, 340]
    - [430, 332]
    - [760, 350]
    - [1180, 520]
    - [430, 720]
    - [120, 540]
  closed: true
  # OPTIONAL cold-start seed only. Eyeball with a stopwatch. Not used once the
  # per-segment travel-time estimator has enough matched plates.
  approx_loop_seconds: 108

cameras:
  - id: cam_kitchen
    source_id: pi-01/cam-1      # physical source: Raspberry Pi / local USB-port camera
    role: source              # source = kitchen output; counts injected plates, no billing
    counting_point_px: [150, 430]
    view_span_px: [[120, 400], [230, 470]]

  - id: cam_t01
    role: table
    table_id: T01
    view_span_px: [[430, 332], [760, 350]]   # two points ON the path = upstream/downstream edge
    counting_point_px: [470, 335]            # on the path, inside the span; default = upstream edge
    pickup_zone_px: [[440, 334], [740, 349]] # optional; with 1:1 camera:table, defaults to the whole span
```

## Derived by `server` (never authored)

- `path_px` → polyline → cumulative length → normalised arc-length `s in [0, 1)`.
- `marker_px` (or `counting_point_px`) → the camera's checkpoint `s_c`.
- Checkpoints ordered around the loop → **segments** between consecutive cameras. A camera's
  span is its segment; hand-drawn `view_span_px` and `pickup_zone_px` are not used by fusion.
- Expected segment travel time is seeded by `approx_loop_seconds * segment_len` and then
  learned from matched plates.
- A camera with `turn_point_px` starts a handoff-only segment (never billed).
- Per-segment table membership (`role: table` cameras whose checkpoint lies in the segment)
  → which table a pickup in that segment is attributed to.

## Editor validation (before save)

- Every camera has a `view_span_px` (2 points, both near the path) and a `counting_point_px` on the path within the span.
- No duplicate camera `id`.
- Exactly the camera ids that are publishing on the broker are offered (warn on mismatch).
- Coverage overlay: shade the path green (≥2 cameras) / yellow (1) / red (0). Warn on any
  red segment or any `role: table` whose pickup zone is covered by only its own camera.
