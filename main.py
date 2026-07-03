"""main.py – Entry point for the mmWave posture & fall detection system.

Run modes
---------
  python main.py              # live detection
  python main.py empty_cal    # empty-room baseline  (run first)
  python main.py calibrate    # posture calibration  (run second)
"""

import argparse

from area_of_interest import AOI_CONFIG
from calibration import load_calibration, run_calibration_wizard
from empty_calibration import run_empty_calibration, load_empty_cal, is_ghost
from fall_detector import FallDetector
from logger import log_frame
from motion_history import MotionHistory
from mqtt_receiver import MQTTReceiver
from posture_classifier import PostureClassifier
from target_tracker import TargetTracker, parse_all_targets

# ── Pipeline instances ────────────────────────────────────────────────────────
_tracker    = TargetTracker(max_lost_frames=5)
_history    = MotionHistory(window=10)
_classifier = PostureClassifier()
_fall_det   = FallDetector()

# Ghost baseline loaded once at startup
_empty_data = load_empty_cal()
_ghosts     = _empty_data["ghosts"] if _empty_data else []


# ── Per-frame processing ──────────────────────────────────────────────────────

def _on_frame(payload: dict) -> None:
    log_frame(payload)

    # All targets parsed from this frame
    raw_targets = parse_all_targets(payload)

    # AOI-filtered, ghost-suppressed, capped at max_targets
    aoi_targets = AOI_CONFIG.filter_targets(raw_targets)
    aoi_targets = [t for t in aoi_targets if not is_ghost(t["x"], t["y"], _ghosts)]

    # Select / lock onto primary target
    target = _tracker.update(payload)
    if target is None:
        print("[FRAME] No target in AOI")
        return

    # Smooth the primary target's coordinates
    _history.push(target["x"], target["y"], target["z"])
    smoothed = _history.smoothed()
    if smoothed is None:
        return

    # Classify using smoothed Z + all AOI targets for spread
    posture    = _classifier.update(smoothed["z"], aoi_targets)
    transition = _classifier.transition
    floor_h    = AOI_CONFIG.sensor_height - smoothed["z"]

    # Fall detection uses floor height
    prev_z    = _history.previous_smoothed_z()
    prev_fh   = (AOI_CONFIG.sensor_height - prev_z) if prev_z is not None else None
    fall      = _fall_det.update(floor_h, prev_fh, transition)

    _print_report(target, smoothed, floor_h, aoi_targets, posture, transition, fall)


def _print_report(target, smoothed, floor_h, aoi_targets, posture, transition, fall):
    from posture_classifier import _xy_spread
    spread = _xy_spread(aoi_targets)

    print(f"[FRAME] Target: {target['id'].upper()}  "
          f"(+{len(aoi_targets)} in AOI)")
    print(f"  Raw    X={target['x']:+.2f}m  Y={target['y']:+.2f}m  "
          f"Z={target['z']:.2f}m  floor_h={AOI_CONFIG.sensor_height - target['z']:.2f}m")
    print(f"  Smooth X={smoothed['x']:+.2f}m  Y={smoothed['y']:+.2f}m  "
          f"floor_h={floor_h:.2f}m  spread={spread:.2f}m")
    print(f"  Posture: {posture}", end="")
    if transition:
        print(f"  [{transition}]", end="")
    print()
    if fall:
        print("  *** ALERT: FALL DETECTED ***")


# ── Detection entry point ─────────────────────────────────────────────────────

def run_detection(thresholds: dict | None = None) -> None:
    print("\n" + "=" * 60)
    print("  POSTURE & FALL DETECTION  —  active")
    print("=" * 60)
    print(f"  {AOI_CONFIG.summary()}")

    if thresholds:
        _classifier.update_thresholds(thresholds)
        s_h  = thresholds.get("standing_floor_h", "–")
        si_h = thresholds.get("sitting_floor_h",  "–")
        l_h  = thresholds.get("lying_floor_h",    "–")
        l_sp = thresholds.get("lying_spread",      "–")
        print(f"  Calibrated  standing_h={s_h}  sitting_h={si_h}  "
              f"lying_h={l_h}  spread={l_sp}")
    else:
        print("  Using default thresholds (run calibrate for better accuracy)")

    if _ghosts:
        print(f"  Ghost suppression: {len(_ghosts)} cluster(s) active")
    print("=" * 60 + "\n")

    receiver = MQTTReceiver(frame_callback=_on_frame)
    try:
        receiver.connect_and_loop()
    except ConnectionError as exc:
        print(f"[FATAL] {exc}")
    except KeyboardInterrupt:
        print("\n[INFO] Stopped by user")
    finally:
        receiver.stop()


# ── CLI ───────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="mmWave posture & fall detector")
    parser.add_argument(
        "mode",
        nargs="?",
        default="detect",
        choices=["detect", "empty_cal", "calibrate"],
        help="detect | empty_cal | calibrate",
    )
    args = parser.parse_args()

    if args.mode == "empty_cal":
        run_empty_calibration()
        return
    if args.mode == "calibrate":
        run_calibration_wizard()
        return

    thresholds = load_calibration()
    run_detection(thresholds=thresholds)


if __name__ == "__main__":
    main()
