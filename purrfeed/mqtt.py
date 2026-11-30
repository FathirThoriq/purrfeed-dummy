import os
import time
import cv2
import requests
import paho.mqtt.client as mqtt
from dotenv import load_dotenv

load_dotenv()

BROKER_HOST = os.getenv("MQTT_BROKER_HOST", "20.244.16.50")
BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))
MQTT_USER = os.getenv("MQTT_USER", "")
MQTT_PASS = os.getenv("MQTT_PASS", "")

DEVICE_CODE = os.getenv("DEVICE_CODE", "PF-8F3K2")
ANIMAL_MODE = os.getenv("ANIMAL_MODE", "kucing")
CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", "2"))
API_URL = os.getenv("PREDICT_API_URL", "http://127.0.0.1:5000/api/predict")
API_SECRET_KEY = os.getenv("API_SECRET_KEY", "")

TOPIC_TRIGGER = f"purrfeed/{DEVICE_CODE}/trigger"
TOPIC_FOOD_LEVEL = f"purrfeed/{DEVICE_CODE}/food_level"
FOOD_LEVEL_API_URL = os.getenv("FOOD_LEVEL_API_URL", "http://127.0.0.1:5000/api/food-level")


def open_camera(index: int):
    # Backend kamera untuk Windows
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)

    if not cap.isOpened():
        # Coba backend alternatif Windows
        cap = cv2.VideoCapture(index, cv2.CAP_MSMF)

    if not cap.isOpened():
        raise RuntimeError(
            f"Gagal membuka webcam JETE W7 pada index {index}"
        )

    # Atur resolusi kamera
    cap.set(cv2.CAP_PROP_FOURCC,
            cv2.VideoWriter_fourcc(*"MJPG"))

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    return cap


def capture_and_send():
    cap = None
    try:
        cap = open_camera(CAMERA_INDEX)
        # Warm-up 8 frame agar sensor JETE W7 bangun dari standby & auto-exposure pas
        ret, frame = False, None
        for _ in range(8):
            ret, frame = cap.read()
            time.sleep(0.05)

        if not ret or frame is None:
            print(f"[CAM ERROR] Gagal membaca frame dari JETE W7 (index {CAMERA_INDEX}).")
            return
    except Exception as e:
        print(f"[CAM ERROR] {e}")
        return
    finally:
        if cap is not None:
            cap.release()

    frame_small = cv2.resize(frame, (640, 480))
    ok, img_encoded = cv2.imencode(".jpg", frame_small, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        print("[CAM ERROR] Gagal meng-encode JPEG.")
        return

    files = {"file": ("jete_capture.jpg", img_encoded.tobytes(), "image/jpeg")}
    data = {"code": DEVICE_CODE, "source": "webcam", "mode": ANIMAL_MODE}
    headers = {"X-API-Key": API_SECRET_KEY} if API_SECRET_KEY else {}

    print(f"[HTTP POST] Mengirim frame JETE W7 ke {API_URL}...")
    try:
        res = requests.post(API_URL, files=files, data=data, headers=headers, timeout=15)
        print(f"[SERVER {res.status_code}] Response: {res.text}")
    except requests.RequestException as e:
        print(f"[HTTP ERROR] {e}")


def main():
    # Tes cepat saat startup untuk memastikan index kamera valid
    print(f"[INIT] Mengecek webcam JETE W7 (index {CAMERA_INDEX})...")
    test_cap = open_camera(CAMERA_INDEX)
    ok, _ = test_cap.read()
    test_cap.release()
    if not ok:
        print(f"[WARNING] Index {CAMERA_INDEX} terbuka tapi belum menghasilkan frame. Cek daftar device dengan 'v4l2-ctl --list-devices'.")
    else:
        print(f"[INIT] Webcam JETE W7 (index {CAMERA_INDEX}) siap!")

    def on_connect(client, userdata, flags, rc, properties=None):
        if rc == 0 or str(rc) == "Success":
            print(f"[MQTT] Terhubung ke broker ({BROKER_HOST}:{BROKER_PORT}). Subscribe: {TOPIC_TRIGGER}, {TOPIC_FOOD_LEVEL}")
            client.subscribe(TOPIC_TRIGGER)
            client.subscribe(TOPIC_FOOD_LEVEL)
        else:
            print(f"[MQTT ERROR] Gagal konek, rc={rc} (Cek username/password MQTT di .env)")

    def on_message(client, userdata, msg):
        payload = msg.payload.decode().strip()
        if msg.topic == TOPIC_FOOD_LEVEL:
            try:
                distance_cm = float(payload)
                res = requests.post(FOOD_LEVEL_API_URL,
                                    json={"code": DEVICE_CODE, "distance_cm": distance_cm},
                                    timeout=5)
                print(f"[FOOD LEVEL] {distance_cm:.1f} cm -> server {res.status_code}")
            except (ValueError, requests.RequestException) as exc:
                print(f"[FOOD LEVEL ERROR] {exc}")
            return
        if payload == "TRIGGER_CAM":
            print("\n==========================================")
            print("[TRIGGER] Objek terdeteksi! Mengambil gambar...")
            capture_and_send()
            print("==========================================\n")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if MQTT_USER:
        client.username_pw_set(MQTT_USER, MQTT_PASS)

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(BROKER_HOST, BROKER_PORT, 60)

    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print("\n[STOP] Camera worker dihentikan.")


if __name__ == "__main__":
    main()