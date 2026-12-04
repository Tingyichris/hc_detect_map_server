"""Server settings: values from `constants.py`, overridable by HCDMAP_* env vars (start.py)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from typing import Any

from . import constants as C


@dataclass(slots=True)
class MqttCfg:
    host: str = C.MQTT_HOST
    port: int = C.MQTT_PORT
    username: str = C.MQTT_USERNAME
    password: str = C.MQTT_PASSWORD
    client_id: str = C.MQTT_CLIENT_ID


@dataclass(slots=True)
class BackendCfg:
    url: str = C.BACKEND_URL
    service_token: str = C.BACKEND_SERVICE_TOKEN
    retry_queue_path: str = C.BACKEND_RETRY_QUEUE_PATH


@dataclass(slots=True)
class WsCfg:
    host: str = C.WS_HOST
    port: int = C.WS_PORT


@dataclass(slots=True)
class FusionCfg:
    match_window_s: float = C.FUSION_MATCH_WINDOW_S
    reacquire_window_s: float = C.FUSION_REACQUIRE_WINDOW_S
    twin_window_s: float = C.FUSION_TWIN_WINDOW_S


@dataclass(slots=True)
class Config:
    store_id: str = C.STORE_ID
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


def load() -> Config:
    cfg = Config()
    if "HCDMAP_STORE_ID" in os.environ:
        cfg.store_id = os.environ["HCDMAP_STORE_ID"]
    _apply_env("HCDMAP_MQTT", cfg.mqtt)
    _apply_env("HCDMAP_BACKEND", cfg.backend)
    _apply_env("HCDMAP_WS", cfg.ws)
    _apply_env("HCDMAP_FUSION", cfg.fusion)
    return cfg
