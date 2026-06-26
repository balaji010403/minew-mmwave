import json
import time
import paho.mqtt.client as mqtt

# --- CONFIGURATION PARAMETERS ---
MQTT_BROKER = "localhost"
MQTT_PORT = 1883
MQTT_TOPIC = "/MSR01/ac233fc1fa12/radar"

# --- MQTT HANDLER CALLBACKS ---
def on_connect(client, userdata, flags, rc, properties=None):
    """Callback triggered upon establishing a connection to the broker."""
    # In Paho v2, rc is an integer or ReasonCode object. 0 means success.
    if str(rc) == "0" or rc == 0:
        print(f"[SUCCESS] Connected cleanly to broker: {MQTT_BROKER}")
        client.subscribe(MQTT_TOPIC)
        print(f"[INFO] Subscribed and listening to: {MQTT_TOPIC}\n")
    else:
        print(f"[ERROR] Connection failed with return code: {rc}")

def on_message(client, userdata, msg):
    """Callback triggered whenever a new radar payload is published."""
    try:
        payload_str = msg.payload.decode("utf-8")
        data = json.loads(payload_str)
        
        timestamp = data.get("timestamp")
        mac = data.get("mac")
        radar_block = data.get("radar", {})
        payload_type = radar_block.get("type")
        
        print(f"--- New Frame Captured [{timestamp}] from MAC: {mac} ---")
        
        if payload_type == "coord":
            target_count = radar_block.get("num", "0")
            coords = radar_block.get("coord", {})
            print(f"Active Targets Tracked: {target_count}")
            
            for target_id, coord_str in coords.items():
                # Clean and parse the coordinate string "(Xm, Ym, Zm)"
                clean_str = coord_str.replace("(", "").replace(")", "").replace("m", "")
                x_str, y_str, z_str = clean_str.split(",")
                
                x, y, z = float(x_str), float(y_str), float(z_str)
                
                print(f"  -> {target_id.upper()}: X={x:+.2f}m (Lat) | Y={y:.2f}m (Depth) | Z={z:.2f}m (Height)")
        else:
            print(f"Received alternate data packet type: {payload_type}")
            
        print("-" * 60 + "\n")

    except Exception as e:
        print(f"[EXCEPTION] Failed to parse message packet: {e}")

# --- MAIN ENGINE INITIALIZATION ---
def main():
    # CRITICAL PAHO V2 UPDATE: CallbackAPIVersion must be declared
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message

    print("[STARTING] Launching live 60GHz mmWave Python listener pipeline...")
    try:
        client.connect(MQTT_BROKER, MQTT_PORT, 60)
    except Exception as e:
        print(f"[FATAL] Could not reach Mosquitto broker: {e}")
        return

    client.loop_forever()

if __name__ == "__main__":
    main()