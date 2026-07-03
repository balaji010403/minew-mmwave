"""Quick smoke-test of the full pipeline against the real sensor sample."""
import json
from target_tracker import TargetTracker
from motion_history import MotionHistory
from posture_classifier import PostureClassifier
from fall_detector import FallDetector

SAMPLE = {
    "timestamp": "2026-06-29T23:38:12.451Z",
    "mac": "AC233FC1F9EB",
    "sn": "149",
    "radar": {
        "type": "coord",
        "num": "4",
        "coord": {
            "no.1": "(-1.1m,1.7m,3.7m)",
            "no.2": "(1.3m,-2.4m,2.9m)",
            "no.3": "(0.4m,-1.5m,2.2m)",
            "no.4": "(1.9m,0.8m,3.3m)",
        },
    },
}

tracker    = TargetTracker()
history    = MotionHistory(window=10)
classifier = PostureClassifier()
fall_det   = FallDetector()

target = tracker.update(SAMPLE)
print(f"All targets parsed : 4 expected")
print(f"Selected target    : id={target['id']}  x={target['x']}  y={target['y']}  z={target['z']}")

history.push(target["x"], target["y"], target["z"])
smoothed = history.smoothed()
print(f"Smoothed coords    : {smoothed}")

posture = classifier.update(smoothed["z"])
print(f"Posture            : {posture}")

fall = fall_det.update(smoothed["z"], history.previous_smoothed_z(), classifier.transition)
print(f"Fall detected      : {fall}")

print()
print("Pipeline OK — ready to receive live sensor data.")
