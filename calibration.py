"""calibration.py – Posture threshold learning from live MQTT samples.

Collects two features per frame for each posture:
  • floor_height  = sensor_height - raw_Z
  • xy_spread     = mean XY distance of AOI targets from their centroid

Saves to calibration.json with keys:
  standing_floor_h, sitting_floor_h, lying_floor_h,
  lying_spread, sensor_height
"""

import json
import os
import time
from statistics import mean
from typing import Optional

import paho.mqtt.client as mqtt

from area_of_interest import AOI_CONFIG
from empty_calibration import load_empty_cal, is_ghost

CALIBRATION_FILE = "calibration.json"

_BROKER = "10.45.245.125"
_PORT   = 1883
_TOPIC  = "/MSR01/ac233fc1f9eb/radar"

SAMPLE_DURATION = 10   # seconds per posture (increased for better statistics)


# ── Persistence ──────────────────────────────────────────────────────────────

def load_calibration(path: str = CALIBRATION_FILE) -> Optional[dict]:
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if data else None
    except Exception:
        return None


def save_calibration(thresholds: dict, path: str = CALIBRATION_FILE) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(thresholds, fh, indent=2)
    print(f"\n[CAL] Saved → {path}")
    for k, v in thresholds.items():
        print(f"  {k:20s}: {v:.3f}")


def build_thresholds_from_samples(samples: dict) -> dict:
    """Compute mean of each feature list."""
    thresholds = {}
    for key, values in samples.items():
        if values:
            thresholds[key] = round(mean(values), 3)
    return thresholds


# ── XY spread helper ─────────────────────────────────────────────────────────

def _xy_spread(targets: list[dict]) -> float:
    if len(targets) < 2:
        return 0.0
    cx = mean(t["x"] for t in targets)
    cy = mean(t["y"] for t in targets)
    return mean(((t["x"] - cx) ** 2 + (t["y"] - cy) ** 2) ** 0.5 for t in targets)


# ── Live sample collection ────────────────────────────────────────────────────

def collect_samples_for_posture(
    posture_name: str,
    duration: float = SAMPLE_DURATION,
    broker: str = _BROKER,
    port:   int = _PORT,
    topic:  str = _TOPIC,
    ghosts: list = None,
) -> dict:
    """Collect floor_height and xy_spread samples for one posture.

    Returns dict with keys: floor_heights (list[float]), spreads (list[float])
    """
    from target_tracker import parse_all_targets

    ghosts = ghosts or []
    floor_heights: list[float] = []
    spreads:       list[float] = []

    def on_connect(c, u, f, rc, p=None):
        c.subscribe(topic)

    def on_message(c, u, msg):
        try:
            data    = json.loads(msg.payload.decode("utf-8"))
            raw     = parse_all_targets(data)
            valid   = AOI_CONFIG.filter_targets(raw)
            valid   = [t for t in valid if not is_ghost(t["x"], t["y"], ghosts)]

            if not valid:
                return

            # Primary = highest Z (smallest floor height, i.e. lowest point)
            # For posture detection we want the target that best represents
            # the person's body centre — use the one nearest the AOI centre.
            cx = sum(t["x"] for t in valid) / len(valid)
            cy = sum(t["y"] for t in valid) / len(valid)
            primary = min(valid, key=lambda t: (t["x"] - cx)**2 + (t["y"] - cy)**2)

            fh = AOI_CONFIG.sensor_height - primary["z"]
            sp = _xy_spread(valid)
            floor_heights.append(fh)
            spreads.append(sp)
        except Exception:
            pass

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message

    try:
        client.connect(broker, port, 60)
    except Exception as exc:
        print(f"  [CAL] Broker unreachable: {exc}")
        return {"floor_heights": [], "spreads": []}

    client.loop_start()
    for elapsed in range(int(duration)):
        time.sleep(1)
        bar = "#" * (elapsed + 1) + "." * (int(duration) - elapsed - 1)
        print(f"  [{bar}]  samples: {len(floor_heights)}", end="\r", flush=True)
    client.loop_stop()
    client.disconnect()

    print(f"\n  [CAL] {len(floor_heights)} samples for '{posture_name}'")
    if floor_heights:
        print(f"        floor_height: min={min(floor_heights):.2f}  "
              f"mean={mean(floor_heights):.2f}  max={max(floor_heights):.2f} m")
        print(f"        xy_spread:    min={min(spreads):.2f}  "
              f"mean={mean(spreads):.2f}  max={max(spreads):.2f} m")

    return {"floor_heights": floor_heights, "spreads": spreads}


# ── Interactive wizard ────────────────────────────────────────────────────────

def run_calibration_wizard(
    broker: str = _BROKER,
    port:   int = _PORT,
    topic:  str = _TOPIC,
) -> None:
    print("\n" + "=" * 60)
    print("  POSTURE CALIBRATION WIZARD")
    print("=" * 60)
    print(f"  {AOI_CONFIG.summary()}")
    print(f"  Sensor height from floor: {AOI_CONFIG.sensor_height:.2f} m")
    print()

    empty_data = load_empty_cal()
    ghosts = empty_data["ghosts"] if empty_data else []
    if ghosts:
        print(f"  Ghost suppression: {len(ghosts)} cluster(s) loaded.")
    else:
        print("  No empty calibration found.")
        print("  TIP: run  python main.py empty_cal  first.\n")

    print(f"  Each posture is sampled for {SAMPLE_DURATION} seconds.")
    print("  Stay still and centred in the AOI during each capture.\n")

    all_data = {}
    for posture in ("standing", "sitting", "lying"):
        print(f"\n  ── {posture.upper()} ──────────────────────────────────")
        print(f"  Adopt the {posture} posture in the centre of the AOI.")
        input("  Press Enter when ready … ")
        data = collect_samples_for_posture(
            posture, duration=SAMPLE_DURATION,
            broker=broker, port=port, topic=topic, ghosts=ghosts,
        )
        all_data[posture] = data

    # Build threshold dict
    thresholds = {"sensor_height": AOI_CONFIG.sensor_height}
    for posture in ("standing", "sitting", "lying"):
        fhs = all_data[posture]["floor_heights"]
        sps = all_data[posture]["spreads"]
        if fhs:
            thresholds[f"{posture}_floor_h"] = round(mean(fhs), 3)
        if sps and posture == "lying":
            thresholds["lying_spread"] = round(mean(sps), 3)

    if len(thresholds) > 1:
        save_calibration(thresholds)
        _print_decision_boundaries(thresholds)
        print("\n  Run  python main.py  to start detection.")
    else:
        print("\n  [ERROR] No valid samples — calibration aborted.")
    print("=" * 60 + "\n")


def _print_decision_boundaries(th: dict) -> None:
    print("\n  Decision boundaries:")
    s_h  = th.get("standing_floor_h", 0)
    si_h = th.get("sitting_floor_h", 0)
    l_h  = th.get("lying_floor_h", 0)
    l_sp = th.get("lying_spread", 0)

    standing_min = (l_h + s_h) / 2 if s_h and l_h else _DEFAULT_STANDING_MIN
    sitting_min  = (l_h + si_h) / 2 if si_h and l_h else _DEFAULT_SITTING_MIN

    print(f"    floor_height ≥ {standing_min:.2f} m  →  STANDING")
    print(f"    floor_height ≥ {sitting_min:.2f} m  →  SITTING  (if spread < {l_sp*0.6:.2f} m)")
    print(f"    otherwise                →  LYING")


# Import defaults used above for printing
_DEFAULT_STANDING_MIN = 1.20
_DEFAULT_SITTING_MIN  = 0.55
