"""Simple live MQTT terminal viewer that subscribes directly to the broker.

Usage:
  ./.venv-1/Scripts/python.exe live_mqtt_view.py

It prints each incoming MQTT payload immediately and shows the selected primary target.
"""
import argparse
import json
import os

import paho.mqtt.client as mqtt

LOG_FILE = "mqtt_messages.jsonl"
MQTT_PORT = 1883
MQTT_TOPIC = "/MSR01/ac233fc1fa12/radar"
MQTT_TOPICS = [
    "/MSR01/ac233fc1fa12/radar",
    "/MSR01/ac233fc1fa12/radar/coord",
    "MSR01/ac233fc1fa12/radar",
    "radar",
]


def get_broker_settings():
    configured_broker = os.getenv("MQTT_BROKER", "").strip() or "localhost"
    return configured_broker, [configured_broker, "127.0.0.1", "localhost"]


MQTT_BROKER, MQTT_BROKERS = get_broker_settings()


def clear_console():
    os.system("cls" if os.name == "nt" else "clear")


def format_payload(payload_str):
    try:
        payload = json.loads(payload_str)
        return json.dumps(payload, indent=2)
    except Exception:
        return payload_str


def on_connect(client, userdata, flags, rc, properties=None):
    if str(rc) == "0" or rc == 0:
        print(f"[INFO] Connected to MQTT broker at {MQTT_BROKER}:{MQTT_PORT}")
        for topic in MQTT_TOPICS:
            client.subscribe(topic)
        client.subscribe("#")
        print(f"[INFO] Subscribed to {MQTT_TOPIC} and topic variants")
        print("=" * 60)
    else:
        print(f"[ERROR] Connection failed with return code: {rc}")


def on_message(client, userdata, msg):
    payload_str = msg.payload.decode("utf-8", errors="replace")
    print(f"\n[MQTT] Topic: {msg.topic}")
    print(f"[MQTT] Payload: {payload_str}")
    print(format_payload(payload_str))


def connect_to_broker(client):
    for broker in MQTT_BROKERS:
        try:
            client.connect(broker, MQTT_PORT, 60)
            return broker
        except Exception as exc:
            print(f"[WARN] Failed to connect to {broker}:{MQTT_PORT}: {exc}")
    return None


def main():
    parser = argparse.ArgumentParser(description="Live MQTT terminal view")
    parser.add_argument("--broker", help="MQTT broker address", default=MQTT_BROKER)
    args = parser.parse_args()

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message

    broker = args.broker
    if broker not in MQTT_BROKERS:
        MQTT_BROKERS.insert(0, broker)

    broker = connect_to_broker(client)
    if broker is None:
        print("[FATAL] Could not connect to any MQTT broker")
        return

    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print("\nStopped")


if __name__ == "__main__":
    main()
