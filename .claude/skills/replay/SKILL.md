---
name: replay
description: Replay a recorded MQTT capture (jsonl of {topic, payload, ts}) through the fusion engine for regression testing and debugging de-dup / pickup attribution. Use when the user has a capture file and wants to reproduce or diff fusion behaviour.
---

# Replay an MQTT capture through fusion

## Capture format

One JSON object per line: `{"topic": "sushi/store-001/events/cam_t02", "payload": {...}, "ts": 1725800000.1}`.
Record live traffic with:
```
mosquitto_sub -t 'sushi/#' -F '{"topic":"%t","payload":%p,"ts":%U}' > capture.jsonl
```

## Replay

```
python -m hcdmap_server.sim.replay capture.jsonl --map map.json [--pickups out.jsonl] [--trace trace.jsonl]
```

`map.json` is the document served by `GET /api/maps/current`. The replay feeds the capture in
`ts` order through a `FusionEngine` (no broker, no backend), ticking every 0.1 s of capture
time like the live loop, and prints pickups per table / method / segment plus event counters.
`--pickups` writes each pickup as a JSON line; `--trace` writes every fusion decision (the same
records the live server sends to the system log).
