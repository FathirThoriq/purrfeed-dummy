"""MQTT subscriber in the Flask server: feeds `food_level` straight into the dashboard state.

Topics: `purrfeed/{code}/food_level`, payload = jarak (cm) sebagai angka.
"""
import logging
import os
import threading

import paho.mqtt.client as mqtt

from .live import set_food_level

log = logging.getLogger(__name__)

TOPIC_FOOD_LEVEL = "purrfeed/+/food_level"
_started = False


def _on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0 or str(rc) == "Success":
        client.subscribe(TOPIC_FOOD_LEVEL)
        log.info("[MQTT] subscribed %s", TOPIC_FOOD_LEVEL)
    else:
        log.warning("[MQTT] gagal konek broker, rc=%s", rc)


def _on_message(client, userdata, msg):
    try:
        distance_cm = float(msg.payload.decode().strip())
    except (ValueError, UnicodeDecodeError):
        log.warning("[MQTT] payload food_level bukan angka: %r", msg.payload)
        return
    parts = msg.topic.split("/")
    if len(parts) != 3:
        return
    code = parts[1].strip().upper()
    if not code or distance_cm <= 0:
        return
    set_food_level(code, round(distance_cm, 1))


def start():
    global _started
    if _started or os.getenv("PURRFEED_MQTT_SUBSCRIBE", "1") != "1":
        return
    host = os.getenv("MQTT_BROKER_HOST", "").strip()
    if not host:
        log.info("[MQTT] MQTT_BROKER_HOST kosong; subscriber food_level dinonaktifkan")
        return

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    user = os.getenv("MQTT_USER", "").strip()
    if user:
        client.username_pw_set(user, os.getenv("MQTT_PASS", ""))
    client.on_connect = _on_connect
    client.on_message = _on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    try:
        client.connect_async(host, int(os.getenv("MQTT_BROKER_PORT", "1883")), 60)
    except Exception as exc:
        log.warning("[MQTT] subscriber gagal dimulai: %s", exc)
        return

    _started = True
    threading.Thread(target=client.loop_forever, name="mqtt-food-level", daemon=True).start()
    log.info("[MQTT] subscriber food_level aktif ke %s", host)
