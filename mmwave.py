import argparse
import json
import os
import time
from statistics import mean

import paho.mqtt.client as mqtt

# --- CONFIGURATION PARAMETERS ---

def get_broker_settings():
    """Return the MQTT broker host, defaulting to localhost for local VS Code use."""
    configured_broker = os.getenv("MQTT_BROKER", "").strip() or "localhost"
    return configured_broker, [configured_broker, "127.0.0.1", "localhost"]


MQTT_BROKER, MQTT_BROKERS = get_broker_settings()
MQTT_PORT = 1883
MQTT_TOPIC = "/MSR01/ac233fc1fa12/radar"
MQTT_TOPICS = [
    "/MSR01/ac233fc1fa12/radar",
    "/MSR01/ac233fc1fa12/radar/coord",
    "MSR01/ac233fc1fa12/radar",
    "radar",
]
CALIBRATION_FILE = "calibration.json"

# File to persist received MQTT messages (one JSON object per line)
LOG_FILE = "mqtt_messages.jsonl"

# Fixed hardware height installation parameter (from floor to your sensor lens)
SENSOR_HEIGHT_FROM_FLOOR = 2.0  # meters

# Default thresholds for simple rule-based posture and fall detection
STANDING_HEIGHT_MIN = 2.2
SITTING_HEIGHT_MIN = 1.4
LYING_HEIGHT_MAX = 1.4
FALL_DROP_THRESHOLD = 0.7
FALL_LOW_HEIGHT_MAX = 1.4
FALL_CONFIRM_FRAMES = 2

# Human-body height band used to keep the detector focused on a single person target.
MIN_PERSON_Z = 1.0
MAX_PERSON_Z = 3.5
HISTORY_WINDOW_SECONDS = 10.0
SMOOTHING_WINDOW_SAMPLES = 5

# Memory dictionary to track the selected target across frames
# Structure: {"current_target_id": id, "history": [...], "posture": posture, "fall_counter": count, "transition": transition}
state_history = {}


def load_calibration(path=CALIBRATION_FILE):
    """Load saved calibration thresholds if present."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return None


def save_calibration(thresholds, path=CALIBRATION_FILE):
    """Save calibration thresholds to disk."""
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(thresholds, handle, indent=2)


def build_thresholds_from_samples(samples):
    """Build posture thresholds from sample z-values."""
    thresholds = {}
    for posture, values in samples.items():
        if values:
            thresholds[posture] = round(mean(values), 2)
    return thresholds


def classify_posture_with_thresholds(z_value, thresholds):
    """Classify posture from target height using calibration thresholds."""
    standing = thresholds.get("standing", STANDING_HEIGHT_MIN)
    sitting = thresholds.get("sitting", SITTING_HEIGHT_MIN)
    lying = thresholds.get("lying", LYING_HEIGHT_MAX)

    if z_value >= standing:
        return "standing"
    if z_value >= sitting and z_value < standing:
        return "sitting"
    return "lying"


def classify_posture(z_value, thresholds=None):
    """Classify posture from target height using calibration thresholds or defaults."""
    if thresholds:
        return classify_posture_with_thresholds(z_value, thresholds)

    if z_value >= STANDING_HEIGHT_MIN:
        return "standing"
    if z_value >= SITTING_HEIGHT_MIN and z_value < STANDING_HEIGHT_MIN:
        return "sitting"
    return "lying"


def parse_coord_string(coord_str):
    """Convert a coordinate string like '(2.4m,1.5m,2.7m)' into a dict with x, y, z."""
    cleaned = coord_str.replace("(", "").replace(")", "").replace("m", "")
    x, y, z = map(float, cleaned.split(","))
    return {"x": x, "y": y, "z": z}


def select_tracked_target(parsed_targets):
    current_id = state_history.get("current_target_id")
    if current_id is not None:
        for target in parsed_targets:
            if target["id"] == current_id:
                return target
    return max(parsed_targets, key=lambda item: item["z"])


def append_target_history(target, timestamp=None):
    if timestamp is None:
        timestamp = time.time()

    history = state_history.get("history", [])
    history.append({
        "ts": timestamp,
        "id": target["id"],
        "x": target["x"],
        "y": target["y"],
        "z": target["z"],
    })
    cutoff = timestamp - HISTORY_WINDOW_SECONDS
    history = [item for item in history if item["ts"] >= cutoff]
    state_history["history"] = history
    return history


def smooth_target_coords(history, window=SMOOTHING_WINDOW_SAMPLES):
    if not history:
        return None
    relevant = history[-window:]
    count = len(relevant)
    return {
        "x": sum(item["x"] for item in relevant) / count,
        "y": sum(item["y"] for item in relevant) / count,
        "z": sum(item["z"] for item in relevant) / count,
    }


def detect_transition(previous_posture, current_posture):
    if not previous_posture or previous_posture == current_posture:
        return None
    return f"{previous_posture} -> {current_posture}"


def extract_primary_target(payload):
    """Select the most relevant single target for the first-person detector."""
    radar_block = payload.get("radar", {})
    coords = radar_block.get("coord", {})

    if not coords:
        return None

    parsed_targets = []
    for target_id, coord_str in coords.items():
        try:
            parsed = parse_coord_string(coord_str)
            parsed["id"] = target_id
            parsed_targets.append(parsed)
        except Exception:
            continue

    if not parsed_targets:
        return None

    human_targets = [
        target for target in parsed_targets if MIN_PERSON_Z <= target.get("z", 0.0) <= MAX_PERSON_Z
    ]
    if human_targets:
        parsed_targets = human_targets

    return select_tracked_target(parsed_targets)


def collect_samples_for_posture(posture_name, duration=4.0):
    """Collect a short set of Z samples from the MQTT topic for calibration."""
    collected_samples = []

    def on_connect(client, userdata, flags, rc, properties=None):
        client.subscribe(MQTT_TOPIC)

    def on_message(client, userdata, msg):
        try:
            payload_str = msg.payload.decode("utf-8")
            data = json.loads(payload_str)
            primary_target = extract_primary_target(data)
            if primary_target is not None:
                collected_samples.append(primary_target["z"])
        except Exception:
            pass

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message

    try:
        client.connect(MQTT_BROKER, MQTT_PORT, 60)
    except Exception as e:
        print(f"[FATAL] Local broker unreachable: {e}")
        return []

    client.loop_start()
    time.sleep(duration)
    client.loop_stop()
    client.disconnect()

    print(f"[CALIBRATION] Collected {len(collected_samples)} samples for {posture_name}")
    return collected_samples


def detect_fall(previous_target, current_target):
    """Detect a fall when the target drops sharply and stays low."""
    if not previous_target or not current_target:
        return False

    previous_z = previous_target.get("z", 0.0)
    current_z = current_target.get("z", 0.0)
    drop = previous_z - current_z

    if drop >= FALL_DROP_THRESHOLD and current_z <= FALL_LOW_HEIGHT_MAX:
        return True
    return False


def update_state(current_target, thresholds=None):
    """Track the current target state and return posture/fall report."""
    if current_target is None:
        return None

    state_history["current_target_id"] = current_target["id"]
    history = append_target_history(current_target)
    smoothed_target = smooth_target_coords(history)

    posture = classify_posture(smoothed_target["z"], thresholds=thresholds)
    previous = state_history.get("current")
    previous_posture = state_history.get("posture")

    transition = detect_transition(previous_posture, posture)
    state_history["transition"] = transition

    fall_detected = False
    if previous is not None and detect_fall(previous, smoothed_target):
        fall_detected = True
        state_history["fall_counter"] = state_history.get("fall_counter", 0) + 1
    else:
        state_history["fall_counter"] = 0

    state_history["current"] = smoothed_target
    state_history["posture"] = posture
    state_history["fall_detected"] = fall_detected

    return {
        "posture": posture,
        "z": smoothed_target["z"],
        "x": smoothed_target["x"],
        "y": smoothed_target["y"],
        "fall_detected": fall_detected,
        "transition": transition,
        "history_seconds": len(history) and round(history[-1]["ts"] - history[0]["ts"], 2) or 0,
    }


def subscribe_to_topics(client):
    """Subscribe to the main topic and a few common variants for compatibility."""
    for topic in MQTT_TOPICS:
        client.subscribe(topic)
    client.subscribe("#")
    print(f"[INFO] Listening to stream: {MQTT_TOPIC}")
    print("[INFO] Also listening for common MQTT topic variants for debugging")


def on_connect(client, userdata, flags, rc, properties=None):
    """Callback triggered upon establishing a connection to the broker."""
    if str(rc) == "0" or rc == 0:
        print("[SUCCESS] Posture & Fall Detection Engine Active.")
        print(f"[INFO] Monitoring baseline height from floor: {SENSOR_HEIGHT_FROM_FLOOR}m")
        subscribe_to_topics(client)
        print("=" * 50)
    else:
        print(f"[ERROR] Connection failed with return code: {rc}")


def on_message(client, userdata, msg, thresholds=None):
    print(f"\n[MQTT] Topic: {msg.topic}")
    try:
        payload_str = msg.payload.decode("utf-8")
        print(f"[MQTT] Payload: {payload_str}")
        # Persist incoming messages for later inspection or tooling
        try:
            log_mqtt_message(msg.topic, payload_str)
        except Exception:
            pass
        data = json.loads(payload_str)
        primary_target = extract_primary_target(data)

        if primary_target is None:
            print("[FRAME] No target detected")
            return

        state = update_state(primary_target, thresholds=thresholds)
        if state is None:
            return

        posture = state["posture"]
        z_value = state["z"]
        fall_detected = state["fall_detected"]

        print(f"\n[FRAME] Primary Target: {primary_target['id'].upper()}")
        print(f"  -> X={primary_target['x']:+.2f}m | Y={primary_target['y']:+.2f}m | Z={z_value:.2f}m")
        print(f"  -> Posture: {posture}")
        if thresholds:
            print(f"  -> Thresholds: standing >= {thresholds.get('standing', STANDING_HEIGHT_MIN):.2f}m, sitting >= {thresholds.get('sitting', SITTING_HEIGHT_MIN):.2f}m")
        else:
            print(f"  -> Thresholds: standing >= {STANDING_HEIGHT_MIN:.1f}m, sitting >= {SITTING_HEIGHT_MIN:.1f}m")
        if fall_detected:
            print("  -> ALERT: fall detected")

    except Exception as e:
        print(f"Diagnostic error: {e}")


def log_mqtt_message(topic, payload_str, path=LOG_FILE):
    """Append a received MQTT payload to the JSONL log file.

    Each line is a JSON object with keys: `ts` (unix time), `iso` (UTC), `topic`, `payload`.
    """
    try:
        timestamp = time.time()
        iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(timestamp))
        try:
            payload_obj = json.loads(payload_str)
        except Exception:
            payload_obj = {"raw": payload_str}

        entry = {"ts": timestamp, "iso": iso, "topic": topic, "payload": payload_obj}
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    except Exception:
        # Best-effort logging; never raise from the message handler
        pass


def read_recent_messages(n=10, path=LOG_FILE):
    """Return the last `n` logged MQTT messages as Python objects.

    Returns an empty list if the log file doesn't exist or can't be read.
    """
    try:
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.readlines()
        lines = [l.strip() for l in lines if l.strip()]
        recent = lines[-n:]
        return [json.loads(l) for l in recent]
    except Exception:
        return []


def connect_to_broker(client):
    """Try the common local broker addresses until one works."""
    for broker in MQTT_BROKERS:
        try:
            client.connect(broker, MQTT_PORT, 60)
            print(f"[INFO] Connected to MQTT broker at {broker}:{MQTT_PORT}")
            return broker
        except Exception as exc:
            print(f"[INFO] Failed to connect to {broker}:{MQTT_PORT}: {exc}")
    return None


def run_detection_client(thresholds=None):
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = lambda client, userdata, msg: on_message(client, userdata, msg, thresholds=thresholds)

    broker = connect_to_broker(client)
    if broker is None:
        print("[FATAL] Local broker unreachable on all tested addresses")
        return

    client.loop_forever()


def run_calibration(mode="calibrate"):
    if mode == "calibrate":
        print("[CALIBRATION] Please stand still for a few seconds, then sit, then lie down.")
        print("[CALIBRATION] The script will collect a short sample for each posture automatically.")

        samples = {"standing": [], "sitting": [], "lying": []}
        for posture in ["standing", "sitting", "lying"]:
            print(f"\n[CALIBRATION] Please move to {posture} posture.")
            input(f"Press Enter when you are ready to capture {posture} samples... ")
            posture_samples = collect_samples_for_posture(posture, duration=4.0)
            if posture_samples:
                samples[posture] = posture_samples
            else:
                print(f"[CALIBRATION] No samples captured for {posture}; skipping.")

        thresholds = build_thresholds_from_samples(samples)
        save_calibration(thresholds)
        print("[CALIBRATION] Saving calibration values...")
        print(f"[CALIBRATION] Saved thresholds: {thresholds}")


def main():
    parser = argparse.ArgumentParser(description="mmWave posture and fall detector")
    parser.add_argument("mode", nargs="?", default="detect", choices=["detect", "calibrate"], help="Run calibration or detection")
    args = parser.parse_args()

    if args.mode == "calibrate":
        run_calibration(mode="calibrate")
        return

    thresholds = load_calibration()
    if thresholds:
        print(f"[INFO] Loaded calibration: {thresholds}")
    else:
        print("[INFO] No calibration file found; using default thresholds")
    run_detection_client(thresholds=thresholds)


if __name__ == "__main__":
    main()