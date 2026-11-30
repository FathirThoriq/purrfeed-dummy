"""In-memory realtime state shared by the HTTP routes and the MQTT subscriber."""
import time

FOOD_LEVEL_STALE_SECONDS = 15.0
LATEST_FOOD_LEVEL = {}  # kode alat -> jarak sensor level pakan terakhir


def set_food_level(code, distance_cm):
    LATEST_FOOD_LEVEL[code] = {"distance_cm": float(distance_cm), "ts": time.time(), "code": code}
    return LATEST_FOOD_LEVEL[code]
