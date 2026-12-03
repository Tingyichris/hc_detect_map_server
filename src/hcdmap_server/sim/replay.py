"""Replay a recorded MQTT capture through fusion, without a broker or backend.

Capture: one JSON object per line, `{"topic": ..., "payload": {...}, "ts": <receive time>}`.
Map: the document served by `GET /api/maps/current`.

    python -m hcdmap_server.sim.replay capture.jsonl --map map.json [--pickups out.jsonl]

Prints a summary: pickups per table and method, track_lost count, plates still on the belt.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from ..__main__ import _logical_camera
from ..config import Config
from ..fusion.engine import FusionEngine
from ..fusion.pickup import Pickup, decision_record, detect
from ..map.model import TrackMap
from ..mqtt.consumer import Consumer
from ..mqtt.schema import CameraStatus, PlateEvent

TICK_S = 0.1


def replay(
    records: Iterable[dict], track_map: TrackMap, cfg: Config, trace: list[dict] | None = None
) -> tuple[list[Pickup], dict]:
    """Feed records in order, ticking every TICK_S of capture time like the live loop.
    Fusion decisions are appended to `trace` when given (same records as the live log)."""
    engine = FusionEngine(cfg, track_map)
    consumer = Consumer(cfg)
    camera_states: dict[str, str] = {}
    pickups: list[Pickup] = []
    stats: Counter[str] = Counter()
    clock: float | None = None

    def advance(until: float) -> None:
        nonlocal clock
        clock = until if clock is None else clock
        while clock <= until:
            for departure in engine.tick(clock):
                pickup = detect(
                    departure, engine.map, camera_states=camera_states, coldstart_done=False
                )
                engine.trace.append(decision_record(departure, pickup, engine.map))
                if pickup is not None:
                    pickups.append(pickup)
            clock += TICK_S
        if trace is not None:
            trace.extend(engine.trace)
        engine.trace.clear()

    for record in records:
        ts = float(record["ts"])
        advance(ts)
        msg = consumer._parse(record["topic"], json.dumps(record["payload"]).encode())
        if isinstance(msg, PlateEvent):
            logical = _logical_camera(engine, msg.source_id or msg.camera_id)
            if logical is None:
                stats["ignored_unmapped"] += 1
                continue
            stats[msg.event] += 1
            engine.on_event(msg.model_copy(update={"camera_id": logical, "ts": ts}))
        elif isinstance(msg, CameraStatus):
            logical = _logical_camera(engine, msg.source_id or msg.camera_id)
            if logical is not None:
                camera_states[logical] = msg.state
    if clock is not None:
        advance(clock + 120.0)  # let every pending plate be decided
    stats.update(engine.counters)
    stats["plates_left"] = len(engine.plates)
    return pickups, dict(stats)


def summarize(pickups: list[Pickup], stats: dict) -> dict:
    return {
        "events": stats,
        "pickups": len(pickups),
        "by_table": dict(sorted(Counter(p.table_id or "-" for p in pickups).items())),
        "by_method": dict(Counter(p.method for p in pickups)),
        "by_segment": dict(
            Counter(f"{p.segment[0]}>{p.segment[1]}" for p in pickups).most_common()
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--map", type=Path, required=True)
    parser.add_argument("--pickups", type=Path, help="write each pickup as a JSON line")
    parser.add_argument("--trace", type=Path, help="write each fusion decision as a JSON line")
    args = parser.parse_args()

    track_map = TrackMap.from_dict(json.loads(args.map.read_text(encoding="utf-8")))
    with args.capture.open(encoding="utf-8") as lines:
        records = sorted(
            (json.loads(line) for line in lines if line.strip()), key=lambda r: r["ts"]
        )
    trace: list[dict] = []
    pickups, stats = replay(records, track_map, Config(), trace)
    if args.trace:
        with args.trace.open("w", encoding="utf-8") as out:
            out.writelines(json.dumps(item, ensure_ascii=False) + "\n" for item in trace)
    print(json.dumps(summarize(pickups, stats), ensure_ascii=False, indent=2))
    if args.pickups:
        with args.pickups.open("w", encoding="utf-8") as out:
            for p in pickups:
                out.write(
                    json.dumps(
                        {
                            "gid": p.gid,
                            "table_id": p.table_id,
                            "class": p.plate_class,
                            "ts": p.ts,
                            "method": p.method,
                            "segment": p.segment,
                        }
                    )
                    + "\n"
                )


if __name__ == "__main__":
    main()
