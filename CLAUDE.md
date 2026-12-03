# CLAUDE.md — hcdmap server (fusion engine)

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Standalone project. Sibling projects `backend/` and `frontend/` are separate repos; this one
talks to them only over HTTP (results feed) and WebSocket (live feed). Contracts it must honour
are in `docs/`: `mqtt-contract.md`, `api-contract.md`, `map-schema.md`.

## What it does

Consumes the per-camera MQTT streams from the Raspberry Pis (detection runs on the Pis — NOT
here), and:
- de-duplicates plates seen by multiple cameras,
- reconstructs which plates are on the conveyor track right now,
- detects plates that leave the belt and attributes each to the table where it disappeared.

Results (pickups, anomalies, camera status) are POSTed to `backend`. Live plate positions are
pushed to `frontend` over WebSocket on :8001. Fusion holds its own restart state locally.

## Run

```
pip install -e ".[dev]"
docker compose up -d                      # local Mosquitto broker
python -m hcdmap_server                    # needs backend reachable for GET /api/maps/current
python -m hcdmap_server.sim.fake_pi --scenario normal   # traffic without hardware (see /sim)
pytest
```

Config: `config/server.toml` (copy `server.example.toml`), overridable by `HCDMAP_*` env vars.

## Module map

| Module | Responsibility |
|--------|----------------|
| `mqtt/schema.py` | pydantic models for the MQTT payloads (mirror `docs/schemas/`). |
| `mqtt/consumer.py` | subscribe `sushi/<store>/#`, validate, drop-detect via `seq`, quarantine bad payloads / large clock skew. |
| `map/model.py` | typed map (`Track`, `Camera`, `Segment`); load from `GET backend/api/maps/current`; hot-reload on `config/map`. |
| `map/geometry.py` | polyline → arc-length `s`; project pixel → `s`; loop distance with wrap; segments from counting lines. **Pure, unit-tested.** |
| `fusion/travel_time.py` | online per-segment travel-time estimator (median of recent matched entry-to-entry Δt). Replaces belt speed; seeded from `approx_loop_seconds`. |
| `fusion/plate.py` | `Plate`: one identity (`gid`), which camera holds / last held it, `confirmed`, dashboard motion. |
| `fusion/matching.py` | pure candidate selection: upstream handoff (incl. skipping one blind camera), same-camera re-acquire, orphan merge. |
| `fusion/engine.py` | applies camera events to plates; `tick` decides overdue plates → `Departure`. Every decision is appended to `engine.trace` → backend system log (`fusion`). |
| `fusion/pickup.py` | `Departure` → table attribution (`offbelt_confirmed` / `conservation` / `occluded_suspect`). |
| `sim/replay.py` | replay a recorded MQTT capture through fusion (`python -m hcdmap_server.sim.replay`). |
| `fusion/coldstart.py` | inventory plates already on the belt over one loop; counts `estimated` until done. |
| `track/state.py` | `TrackState`: plates, per-table tallies, integrity. Snapshot-serialisable. |
| `state/snapshot.py` | periodic local snapshot + restore (survives backend downtime). |
| `sink/backend_client.py` | idempotent `POST` to backend with deterministic `event_id`; durable local retry queue. |
| `ws/server.py` | FastAPI WS on :8001 → `plates` / `camera_status` / `pickup` / `belt`. |

## Key design decisions

- **1D track coordinate `s`** is derived from the map's clicked polyline; never hand-authored.
- **No belt-speed input.** Per-segment travel time is learned online from matched plates.
- **One identity drives both the map and the bill.** Each `gid` knows the furthest camera
  that entered it. A plate is decided only when no camera holds it and it is overdue at the
  next two cameras; it is then billed to that last camera's segment table. Billing needs the
  plate to have been handed over between two cameras (`confirmed`); a same-class orphan that
  appeared at the same pass or downstream is merged instead (split Pi IDs, late arrivals).
  A second Pi ID entering the same camera within `twin_window_s` (1.5 s) of a plate is that
  plate (real plates are >= ~2.5 s apart); it never takes an upstream identity.
  See `fusion/engine.py` docstring.
- **Every event source must be placed on the map.** Events from a `pi/camera` source that no
  map camera uses are ignored (never matched by short camera name).
- **`server → backend` is a one-way idempotent feed.** `event_id` = uuid5 of stable fields;
  backend upserts. Local retry queue; pickups are never dropped.
- **Camera roles:** `table` (has `table_id`, billable) or `source` (kitchen output — injection
  count for whole-loop conservation; a "pickup" there is a non-billable `kitchen_removal`).

## Invariants

- `track_id` is per-camera; only `gid` crosses cameras.
- Travel times are entry-to-entry (`exit` / `track_lost` arrive after the Pi's delay).
- Never block the MQTT consume loop on backend I/O — `sink` is fire-and-queue.
- All timestamps are epoch seconds; base matching tolerance ~1.5–2 s; hosts run NTP.

## Conventions

- ruff for lint + format (hook on save). `src/` layout. Python ≥ 3.11, asyncio throughout.
