"""empty_calibration.py – Baseline noise-floor calibration for an empty room.

Workflow
--------
1. Operator runs:  python main.py empty_cal
2. Terminal prints a 10-second countdown — everyone leaves the area.
3. For 30 seconds the system listens to the live radar stream and records
   every target coordinate that appears inside the AOI.
4. The result is a set of "ghost" coordinate clusters that represent
   persistent reflections/noise, saved to  empty_cal.json.
5. During normal detection, any target whose (x, y) position sits within
   NOISE_RADIUS metres of a known ghost cluster is suppressed.

File format (empty_cal.json)
----------------------------
{
  "ghosts": [
    {"x": 0.12, "y": -0.34, "z": 1.82, "count": 47},
    ...
  ],
  "collected_at": "2026-07-03T14:00:00",
  "duration_s": 30
}
"""

import json
import os
import time
from datetime import datetime
from statistics import mean
from typing import Optional

import paho.mqtt.client as mqtt

from area_of_interest import AOI_CONFIG

EMPTY_CAL_FILE = "empty_cal.json"
NOISE_RADIUS = 0.25      # metres — ghost suppression radius
COUNTDOWN_S  = 10        # seconds to clear the room
COLLECTION_S = 30        # seconds of empty-room recording
MIN_GHOST_HITS = 5       # a cluster must appear at least this many times

_BROKER = "10.45.245.125"
_PORT   = 1883
_TOPIC  = "/MSR01/ac233fc1f9eb/radar"


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def load_empty_cal(path: str = EMPTY_CAL_FILE) -> Optional[dict]:
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def save_empty_cal(data: dict, path: str = EMPTY_CAL_FILE) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    print(f"[EMPTY_CAL] Saved → {path}  ({len(data['ghosts'])} ghost clusters)")


# ---------------------------------------------------------------------------
# Ghost suppression (used by target_tracker at runtime)
# ---------------------------------------------------------------------------

def is_ghost(x: float, y: float, ghosts: list[dict]) -> bool:
    """Return True if (x, y) is within NOISE_RADIUS of any known ghost."""
    for g in ghosts:
        dist = ((x - g["x"]) ** 2 + (y - g["y"]) ** 2) ** 0.5
        if dist <= NOISE_RADIUS:
            return True
    return False


# ---------------------------------------------------------------------------
# Collection
# ---------------------------------------------------------------------------

def _cluster_raw_points(raw: list[dict]) -> list[dict]:
    """Very simple grid-cell clustering: 0.25 m cells."""
    CELL = NOISE_RADIUS
    cells: dict[tuple, list[dict]] = {}
    for pt in raw:
        key = (round(pt["x"] / CELL), round(pt["y"] / CELL))
        cells.setdefault(key, []).append(pt)

    ghosts = []
    for pts in cells.values():
        if len(pts) >= MIN_GHOST_HITS:
            ghosts.append({
                "x":     round(mean(p["x"] for p in pts), 3),
                "y":     round(mean(p["y"] for p in pts), 3),
                "z":     round(mean(p["z"] for p in pts), 3),
                "count": len(pts),
            })
    return ghosts


def run_empty_calibration(
    broker: str = _BROKER,
    port:   int = _PORT,
    topic:  str = _TOPIC,
) -> None:
    """Interactive empty-room calibration wizard."""
    from target_tracker import parse_all_targets

    print("\n" + "=" * 55)
    print("  EMPTY-ROOM CALIBRATION")
    print("=" * 55)
    print(f"  {AOI_CONFIG.summary()}")
    print()
    print("  Please make sure the area is COMPLETELY EMPTY.")
    print(f"  You have {COUNTDOWN_S} seconds to leave the detection zone.\n")

    for remaining in range(COUNTDOWN_S, 0, -1):
        print(f"  Starting in {remaining:2d} s …", end="\r", flush=True)
        time.sleep(1)
    print("\n  [EMPTY_CAL] Recording started — do NOT enter the area.")
    print(f"  [EMPTY_CAL] Collecting for {COLLECTION_S} seconds …\n")

    raw_points: list[dict] = []

    def on_connect(c, u, f, rc, p=None):
        c.subscribe(topic)

    def on_message(c, u, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8"))
            targets = parse_all_targets(data)
            for t in targets:
                if AOI_CONFIG.contains(t["x"], t["y"]):
                    raw_points.append({"x": t["x"], "y": t["y"], "z": t["z"]})
        except Exception:
            pass

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message

    try:
        client.connect(broker, port, 60)
    except Exception as exc:
        print(f"[EMPTY_CAL] Broker unreachable: {exc}")
        return

    client.loop_start()
    # Progress bar
    for elapsed in range(COLLECTION_S):
        time.sleep(1)
        bar = "#" * (elapsed + 1) + "." * (COLLECTION_S - elapsed - 1)
        pct = int((elapsed + 1) / COLLECTION_S * 100)
        print(f"  [{bar}] {pct:3d}%  raw points: {len(raw_points)}", end="\r", flush=True)
    client.loop_stop()
    client.disconnect()

    print(f"\n\n  [EMPTY_CAL] Collection complete. Raw points: {len(raw_points)}")

    ghosts = _cluster_raw_points(raw_points)
    result = {
        "ghosts":       ghosts,
        "collected_at": datetime.now().isoformat(timespec="seconds"),
        "duration_s":   COLLECTION_S,
    }
    save_empty_cal(result)

    if ghosts:
        print(f"  [EMPTY_CAL] Found {len(ghosts)} persistent ghost cluster(s):")
        for g in ghosts:
            print(f"    x={g['x']:+.2f}  y={g['y']:+.2f}  z={g['z']:.2f}  hits={g['count']}")
    else:
        print("  [EMPTY_CAL] No persistent ghosts found — clean environment.")
    print("=" * 55 + "\n")
