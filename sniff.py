"""sniff.py – Diagnostic subscriber.

Subscribes to the catch-all wildcard '#' and prints every message
that arrives on the broker.  Run this first to discover the exact
topic the MSR01 sensor is publishing on.

Usage:
    python sniff.py

Press Ctrl+C to stop.
"""

import json
import paho.mqtt.client as mqtt

BROKER = "localhost"
PORT = 1883


def on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0:
        client.subscribe("#")
        print(f"[SNIFF] Connected to {BROKER}:{PORT}")
        print("[SNIFF] Listening for ALL topics (wildcard #) …")
        print("[SNIFF] Point your MSR01 sensor at this machine's IP and wait for data.")
        print("=" * 60)
    else:
        print(f"[SNIFF] Connection refused rc={rc}")


def on_message(client, userdata, msg):
    raw = msg.payload.decode("utf-8", errors="replace")
    print(f"\n[TOPIC]   {msg.topic}")
    # Try to pretty-print if it is JSON
    try:
        parsed = json.loads(raw)
        print(f"[PAYLOAD] {json.dumps(parsed, indent=2)}")
    except Exception:
        print(f"[PAYLOAD] {raw}")


client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message

try:
    client.connect(BROKER, PORT, keepalive=60)
    client.loop_forever()
except KeyboardInterrupt:
    print("\n[SNIFF] Stopped.")
except Exception as e:
    print(f"[SNIFF] Could not connect: {e}")
finally:
    client.disconnect()
