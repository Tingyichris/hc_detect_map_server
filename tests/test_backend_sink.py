import json

import httpx

from hcdmap_server.config import Config
from hcdmap_server.sink.backend_client import BackendSink


def _sink(tmp_path, handler) -> BackendSink:
    cfg = Config()
    cfg.backend.retry_queue_path = str(tmp_path / "retry_queue.jsonl")
    sink = BackendSink(cfg)
    sink._client = httpx.AsyncClient(
        base_url="http://backend", transport=httpx.MockTransport(handler)
    )
    return sink


def _queued(sink: BackendSink) -> list[str]:
    path = sink._queue_path
    if not path.exists():
        return []
    return [json.loads(line)["body"]["event_id"] for line in path.read_text().splitlines()]


async def test_queue_is_retried_after_backend_recovers(tmp_path):
    backend_up = False
    posted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if not backend_up:
            return httpx.Response(503)
        posted.append(json.loads(request.content)["event_id"])
        return httpx.Response(200)

    sink = _sink(tmp_path, handler)
    sink._append_disk("pickup", {"event_id": "a"})
    sink._append_disk("pickup", {"event_id": "b"})

    await sink._drain_disk_queue()
    assert _queued(sink) == ["a", "b"]

    backend_up = True
    await sink._drain_disk_queue()
    assert posted == ["a", "b"]
    assert _queued(sink) == []


async def test_failures_submitted_during_drain_are_not_overwritten(tmp_path):
    sink: BackendSink

    def handler(request: httpx.Request) -> httpx.Response:
        # A live result fails and is queued while the drain is in progress.
        sink._append_disk("anomaly", {"event_id": "live"})
        return httpx.Response(200)

    sink = _sink(tmp_path, handler)
    sink._append_disk("pickup", {"event_id": "old"})
    await sink._drain_disk_queue()
    assert _queued(sink) == ["live"]
