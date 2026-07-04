"""main.py – Multi-target hospital patient monitoring system with automatic calibration.

Run modes
---------
  python main.py                  # Multi-target live detection
  python main.py calibrate_full   # Complete calibration workflow (FIRST TIME SETUP)
  python main.py empty_cal        # Empty-room ghost suppression baseline
  python main.py posture_cal      # Posture threshold calibration
  python main.py metrics          # Show session metrics summary
"""

import argparse
import time
from datetime import datetime
from statistics import mean

from area_of_interest import AOI_CONFIG
from calibration import load_calibration
from calibration_pipeline import run_full_calibration_pipeline
from empty_calibration import run_empty_calibration, load_empty_cal, is_ghost
from fall_detector import FallDetector
from logger import log_frame
from metrics_collector import MetricsCollector, FrameMetrics
from motion_detector import MotionDetector
from mqtt_receiver import MQTTReceiver
from multi_target_tracker import MultiTargetTracker
from posture_classifier import PostureClassifier, _xy_spread
from target_tracker import parse_all_targets


# ── Global Pipeline Instances ────────────────────────────────────────────────
_multi_tracker = MultiTargetTracker(max_lost_frames=5, max_targets=10)
_motion_detector = MotionDetector()
_posture_classifier = PostureClassifier()
_fall_detectors = {}  # Dict of per-target fall detectors
_metrics_collector = MetricsCollector()

# Ghost baseline loaded once at startup
_empty_data = load_empty_cal()
_ghosts = _empty_data["ghosts"] if _empty_data else []

_frame_counter = 0


# ── Per-Frame Processing ──────────────────────────────────────────────────────

def _on_frame(payload: dict) -> None:
    """Process one incoming frame from sensor."""
    global _frame_counter
    _frame_counter += 1
    frame_start_time = time.time()
    
    log_frame(payload)

    # Parse raw targets
    raw_targets = parse_all_targets(payload)

    # Filter to AOI
    aoi_targets = AOI_CONFIG.filter_targets(raw_targets)
    aoi_targets = [t for t in aoi_targets if not is_ghost(t["x"], t["y"], _ghosts)]

    # Multi-target tracking
    tracked_targets = _multi_tracker.update(aoi_targets, _frame_counter)

    # Initialize per-target fall detectors on first detection
    for target in _multi_tracker.get_active_targets():
        if target.target_id not in _fall_detectors:
            _fall_detectors[target.target_id] = FallDetector()

    # Process each tracked target
    fall_alert_count = 0
    for target in _multi_tracker.get_active_targets():
        # Motion classification
        target.motion_status = _motion_detector.classify_motion(target)

        # Posture classification (uses smoothed Z + all AOI targets for spread)
        smoothed = target.motion_history.smoothed()
        if smoothed:
            target.posture = _posture_classifier.update(smoothed["z"], aoi_targets)
            floor_h = AOI_CONFIG.sensor_height - smoothed["z"]
            
            # Fall detection
            fall_detector = _fall_detectors[target.target_id]
            transition = _posture_classifier.transition
            prev_z = target.motion_history.previous_smoothed_z()
            prev_fh = (AOI_CONFIG.sensor_height - prev_z) if prev_z else None
            
            is_falling = fall_detector.update(floor_h, prev_fh, transition)
            target.is_falling = is_falling
            target.fall_confidence = fall_detector._candidate_frames / max(1, fall_detector.confirm_frames)
            
            if is_falling:
                fall_alert_count += 1

    # Prepare frame metrics
    frame_time = datetime.now().isoformat()
    active_targets = _multi_tracker.get_active_targets()
    moving_count = sum(1 for t in active_targets if t.motion_status == "moving")
    static_count = sum(1 for t in active_targets if t.motion_status == "static")
    
    posture_counts = {"standing": 0, "sitting": 0, "lying": 0, "unknown": 0}
    for target in active_targets:
        p = target.posture or "unknown"
        if p in posture_counts:
            posture_counts[p] += 1

    processing_time = (time.time() - frame_start_time) * 1000

    frame_metrics = FrameMetrics(
        frame_id=_frame_counter,
        timestamp=frame_time,
        detected_targets=len(raw_targets),
        aoi_targets=len(aoi_targets),
        moving_targets=moving_count,
        static_targets=static_count,
        fall_alerts=fall_alert_count,
        posture_standing=posture_counts["standing"],
        posture_sitting=posture_counts["sitting"],
        posture_lying=posture_counts["lying"],
        posture_unknown=posture_counts["unknown"],
        processing_time_ms=processing_time,
    )

    _metrics_collector.record_frame(frame_metrics)

    # Print frame summary
    _print_frame_summary(
        _frame_counter, raw_targets, aoi_targets, active_targets,
        moving_count, static_count, posture_counts, fall_alert_count
    )

    # Print per-target details
    for target in active_targets:
        _print_target_details(target)


def _print_frame_summary(frame_id, raw, aoi, active, moving, static, postures, falls):
    """Print frame-level summary."""
    print(f"\n[FRAME {frame_id:05d}]  "
          f"Raw: {len(raw)}  AOI: {len(aoi)}  "
          f"Tracked: {len(active)}  "
          f"Moving: {moving}  Static: {static}")
    
    status_parts = []
    if postures["standing"] > 0:
        status_parts.append(f"Standing: {postures['standing']}")
    if postures["sitting"] > 0:
        status_parts.append(f"Sitting: {postures['sitting']}")
    if postures["lying"] > 0:
        status_parts.append(f"Lying: {postures['lying']}")
    if status_parts:
        print(f"  Postures: {' | '.join(status_parts)}")
    
    if falls > 0:
        print(f"  *** {falls} FALL ALERT(S) ***")


def _print_target_details(target):
    """Print per-target details."""
    smoothed = target.motion_history.smoothed()
    if not smoothed:
        return
    
    floor_h = AOI_CONFIG.sensor_height - smoothed["z"]
    spread = "N/A"  # Would need to recalculate with AOI targets
    
    print(f"  {target.target_id:4s}  "
          f"pos: ({smoothed['x']:+.2f}, {smoothed['y']:+.2f}, {floor_h:.2f}m)  "
          f"speed: {target.speed:.3f}m/s  "
          f"motion: {target.motion_status:7s}  "
          f"posture: {target.posture or 'unknown':8s}  "
          f"fall: {target.fall_confidence:.1%}", end="")
    
    if target.is_falling:
        print("  ⚠ FALLING", end="")
    if target.lost_frames > 0:
        print(f"  (lost: {target.lost_frames})", end="")
    print()


# ── Detection Entry Point ─────────────────────────────────────────────────────

def run_detection(thresholds: dict = None) -> None:
    """Start live monitoring with multi-target pipeline."""
    print("\n" + "=" * 70)
    print("  MULTI-TARGET HOSPITAL PATIENT MONITORING  —  ACTIVE")
    print("=" * 70)
    print(f"  {AOI_CONFIG.summary()}")

    if thresholds:
        _posture_classifier.update_thresholds(thresholds)
        print(f"  Calibrated thresholds loaded from calibration.json")
    else:
        print(f"  ⚠ No calibration found; using defaults")
        print(f"    Run: python main.py calibrate_full")

    print(f"  Motion detector threshold: {_motion_detector.velocity_threshold:.3f} m/s")

    if _ghosts:
        print(f"  Ghost suppression: {len(_ghosts)} cluster(s) active")
    print("=" * 70 + "\n")

    receiver = MQTTReceiver(frame_callback=_on_frame)
    try:
        receiver.connect_and_loop()
    except ConnectionError as exc:
        print(f"[FATAL] {exc}")
    except KeyboardInterrupt:
        print("\n[INFO] Stopped by user")
    finally:
        receiver.stop()
        _metrics_collector.export_summary()
        _metrics_collector.print_summary()


# ── CLI ───────────────────────────────────────────────────────────────────────

def main() -> None:
    """Command-line interface."""
    parser = argparse.ArgumentParser(
        description="Hospital patient monitoring with mmWave radar"
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default="detect",
        choices=["detect", "calibrate_full", "empty_cal", "posture_cal", "metrics"],
        help="Operating mode",
    )
    args = parser.parse_args()

    if args.mode == "calibrate_full":
        print("[SETUP] Starting complete calibration workflow...")
        run_full_calibration_pipeline()
        return
    
    if args.mode == "empty_cal":
        print("[SETUP] Running empty-room baseline calibration...")
        run_empty_calibration()
        return
    
    if args.mode == "posture_cal":
        print("[SETUP] Running posture calibration...")
        from calibration import run_calibration_wizard
        run_calibration_wizard()
        return
    
    if args.mode == "metrics":
        print("[INFO] Showing metrics from last session...")
        _metrics_collector.print_summary()
        return

    # Default: live detection
    thresholds = load_calibration()
    run_detection(thresholds=thresholds)


if __name__ == "__main__":
    main()
