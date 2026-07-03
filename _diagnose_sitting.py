"""Diagnose sitting classification with current calibration."""
import json
from posture_classifier import PostureClassifier

with open("calibration.json") as f:
    cal = json.load(f)

c = PostureClassifier(cal)
print("Current thresholds loaded from calibration.json:")
print(f"  sensor_height    = {c.sensor_height:.2f} m")
print(f"  standing_min     = {c.standing_min:.3f} m  (floor_height)")
print(f"  sitting_min      = {c.sitting_min:.3f} m  (floor_height)")
spread_min = c.lying_spread_min
spread_str = "DISABLED" if spread_min is None else f"{spread_min:.3f} m"
print(f"  lying_spread_min = {spread_str}")
print()

lying_fh  = cal.get("lying_floor_h",   -0.064)
sitting_fh = cal.get("sitting_floor_h",  0.51)
print(f"  lying_floor_h    = {lying_fh:.3f}")
print(f"  sitting_floor_h  = {sitting_fh:.3f}")
print(f"  lying_spread     = {cal.get('lying_spread', 0.0):.3f}  ← THIS IS THE PROBLEM")
print()
print("lying_spread = 0.0 means lying_spread_min = 0.0 * 0.6 = 0.0")
print("Any spread ≥ 0.0 is ALWAYS true → every sub-standing target = LYING")
print()

# Show what happens
test_cases = [
    (0.80, [{"x": 0.0, "y": 0.0, "z": 0.80}], "standing"),
    (1.59, [{"x": 0.0, "y": 0.0, "z": 1.59}], "sitting"),
    (2.16, [{"x": 0.0, "y": 0.0, "z": 2.16}], "lying"),
]
print("Classification simulation:")
for raw_z, tgts, expected in test_cases:
    got  = c.classify(raw_z, tgts)
    fh   = c.sensor_height - raw_z
    mark = "OK" if got == expected else "FAIL"
    print(f"  floor_h={fh:+.2f}m  expected={expected:8s}  got={got:8s}  [{mark}]")
