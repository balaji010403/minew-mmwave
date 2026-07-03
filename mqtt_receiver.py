"""mqtt_receiver.py – MQTT connection, subscription, and frame dispatch.

Separates all networking concerns from the detection pipeline.
The caller passes in a *frame_callback* that receives the decoded JSON
payload dict on every radar message.
"""

from typing import Callable, Optional

import paho.mqtt.client as mqtt

# Default connection parameters
DEFAULT_BROKER = "10.45.245.125"
DEFAULT_PORT = 1883
DEFAULT_TOPIC = "/MSR01/ac233fc1f9eb/radar"

# 10.45.245.125 = this machine's WiFi IP on LSPL20.
# The sensor (10.45.245.126) is confirmed connected and publishing to this address.
BROKER_CANDIDATES = [
    "10.45.245.125",  # confirmed working — sensor is on 10.45.245.126
    "localhost",
    "127.0.0.1",
]

TOPIC_VARIANTS = [
    DEFAULT_TOPIC,
    "#",   # catch-all wildcard
]


class MQTTReceiver:
    """Thin wrapper around paho-mqtt that calls *frame_callback* per message."""

    def __init__(
        self,
        frame_callback: Callable[[dict], None],
        broker: str = DEFAULT_BROKER,
        port: int = DEFAULT_PORT,
        topic: str = DEFAULT_TOPIC,
    ) -> None:
        self.frame_callback = frame_callback
        self.broker = broker
        self.port = port
        self.topic = topic

        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2
        )
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def connect_and_loop(self) -> None:
        """Try each candidate broker address then block in loop_forever()."""
        connected_broker = self._try_connect()
        if connected_broker is None:
            raise ConnectionError(
                "Could not reach MQTT broker on any candidate address: "
                + str(BROKER_CANDIDATES)
            )
        print(f"[MQTT] Connected to broker at {connected_broker}:{self.port}")
        self._client.loop_forever()

    def connect_background(self) -> bool:
        """Connect and start a background loop thread.  Returns True on success."""
        connected_broker = self._try_connect()
        if connected_broker is None:
            return False
        self._client.loop_start()
        return True

    def stop(self) -> None:
        """Stop background loop and disconnect cleanly."""
        self._client.loop_stop()
        self._client.disconnect()

    # ------------------------------------------------------------------
    # Internal callbacks
    # ------------------------------------------------------------------

    def _try_connect(self) -> Optional[str]:
        for candidate in BROKER_CANDIDATES:
            try:
                self._client.connect(candidate, self.port, keepalive=60)
                return candidate
            except Exception as exc:
                print(f"[MQTT] {candidate}:{self.port} unreachable – {exc}")
        return None

    def _on_connect(self, client, userdata, flags, rc, properties=None) -> None:
        if rc == 0:
            print("[MQTT] Broker connected – subscribing to topics …")
            for variant in TOPIC_VARIANTS:
                client.subscribe(variant)
                print(f"[MQTT]   subscribed: {variant}")
        else:
            print(f"[MQTT] Connection refused, rc={rc}")

    def _on_message(self, client, userdata, msg) -> None:
        import json

        print(f"\n[MQTT] topic={msg.topic}")
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            print(f"[MQTT] payload={msg.payload.decode('utf-8')}")
            self.frame_callback(payload)
        except Exception as exc:
            print(f"[MQTT] Failed to decode message: {exc}")
