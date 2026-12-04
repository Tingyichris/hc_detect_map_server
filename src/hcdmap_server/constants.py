"""Fusion server settings for the production host (192.168.100.69).

Edit the values here and restart `hcdmap-server`. The production service sets no
environment variables. `start.py` (local development) overrides some of them with
`HCDMAP_*` environment variables so it can run against a local broker and backend.
"""

STORE_ID = "store-001"

# MQTT broker (Mosquitto on .69)
MQTT_HOST = "192.168.100.69"
MQTT_PORT = 1883
MQTT_USERNAME = "HC-A2"
MQTT_PASSWORD = "Hc80636855"
MQTT_CLIENT_ID = "hcdmap-server"

# Backend API (same host); the token must equal the backend's SERVICE_TOKEN.
BACKEND_URL = "http://127.0.0.1:8100"
BACKEND_SERVICE_TOKEN = "YFFhWxIuqSmjtjZQ7e4pbRCL8qg9W4hej-jNfBmwDlc"
BACKEND_RETRY_QUEUE_PATH = "state/retry_queue.jsonl"

# WebSocket for the dashboard (nginx proxies /ws here)
WS_HOST = "127.0.0.1"
WS_PORT = 8001

# Fusion matching windows (seconds)
FUSION_MATCH_WINDOW_S = 2.0
# A camera's new Pi ID this soon after its `track_lost` continues the same plate.
FUSION_REACQUIRE_WINDOW_S = 5.0
# A second Pi ID entering the same camera this soon after a plate is the same plate.
FUSION_TWIN_WINDOW_S = 1.5
