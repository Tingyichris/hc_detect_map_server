"""Load config from TOML with HCDMAP_* env-var overrides."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field, fields

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - 3.10 fallback
    import tomli as tomllib
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)
DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "server.toml"


@dataclass(slots=True)
class MqttCfg:
    host: str = "localhost"
    port: int = 1883
    username: str = ""
    password: str = ""
    client_id: str = "hcdmap-server"


@dataclass(slots=True)
class BackendCfg:
    url: str = "http://localhost:8000"
    service_token: str = "dev-service-token"
    retry_queue_path: str = "state/retry_queue.jsonl"


@dataclass(slots=True)
class WsCfg:
    host: str = "0.0.0.0"
    port: int = 8001


@dataclass(slots=True)
class FusionCfg:
    match_window_s: float = 2.0
    # A camera's new Pi ID this soon after its `track_lost` continues the same plate.
    reacquire_window_s: float = 5.0
    # A second Pi ID entering the same camera this soon after a plate is the same plate.
    twin_window_s: float = 1.5


@dataclass(slots=True)
class Config:
    store_id: str = "store-001"
    mqtt: MqttCfg = field(default_factory=MqttCfg)
    backend: BackendCfg = field(default_factory=BackendCfg)
    ws: WsCfg = field(default_factory=WsCfg)
    fusion: FusionCfg = field(default_factory=FusionCfg)


def _apply_env(prefix: str, obj: Any) -> None:
    for f in fields(obj):
        env_key = f"{prefix}_{f.name}".upper()
        if env_key in os.environ:
            raw = os.environ[env_key]
            cur = getattr(obj, f.name)
            setattr(obj, f.name, type(cur)(raw) if not isinstance(cur, bool) else raw == "1")


def _section(cls: type, name: str, data: dict[str, Any]) -> Any:
    """Build one config section. Keys it no longer has (removed settings still present in an
    older server.toml) are logged and ignored instead of failing startup."""
    raw = data.get(name, {})
    known = {f.name for f in fields(cls)}
    for key in sorted(set(raw) - known):
        log.warning("ignoring unknown config key [%s] %s", name, key)
    return cls(**{k: v for k, v in raw.items() if k in known})


def load(path: Path | None = None) -> Config:
    path = path or DEFAULT_PATH
    data: dict[str, Any] = {}
    if path.exists():
        data = tomllib.loads(path.read_text())

    cfg = Config(
        store_id=data.get("store_id", "store-001"),
        mqtt=_section(MqttCfg, "mqtt", data),
        backend=_section(BackendCfg, "backend", data),
        ws=_section(WsCfg, "ws", data),
        fusion=_section(FusionCfg, "fusion", data),
    )
    for name in sorted(set(data) - {"store_id", "mqtt", "backend", "ws", "fusion"}):
        log.warning("ignoring unknown config key %s", name)

    if "HCDMAP_STORE_ID" in os.environ:
        cfg.store_id = os.environ["HCDMAP_STORE_ID"]
    _apply_env("HCDMAP_MQTT", cfg.mqtt)
    _apply_env("HCDMAP_BACKEND", cfg.backend)
    _apply_env("HCDMAP_WS", cfg.ws)
    _apply_env("HCDMAP_FUSION", cfg.fusion)
    return cfg
