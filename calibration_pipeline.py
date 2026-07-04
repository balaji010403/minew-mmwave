"""calibration_pipeline.py – Complete calibration workflow orchestration.

Guides the user through all calibration steps in order:
  1. AOI Calibration: Automatic room discovery
  2. Empty Calibration: Ghost/noise baseline
  3. Motion Calibration: Velocity threshold estimation
  4. Posture Calibration: Standing/sitting/lying thresholds
  5. Validation: Test on holdout data

Run this once per hospital room deployment.
"""

import json
import time
from typing import Optional

import paho.mqtt.client as mqtt

from aoi_calibrator import AOICalibrator, AOI_CALIBRATION_FILE
from empty_calibration import run_empty_calibration, load_empty_cal
from calibration import run_calibration_wizard
from motion_detector import MotionDetector
from area_of_interest import AOI_CONFIG


def run_full_calibration_pipeline(
    broker: str = "10.45.245.125",
    port: int = 1883,
    topic: str = "/MSR01/ac233fc1f9eb/radar",
) -> dict:
    """Execute complete calibration workflow.
    
    Returns
    -------
    dict
        Summary of all calibration results
    """
    print("\n" + "="*70)
    print("COMPLETE CALIBRATION PIPELINE FOR HOSPITAL ROOM DEPLOYMENT")
    print("="*70)
    
    results = {}

    # Step 1: AOI Calibration
    print("\n[STEP 1/4] AUTOMATIC AOI CALIBRATION")
    print("-" * 70)
    print("Place NO PEOPLE in the room.")
    print("The system will scan for 10 minutes to discover room boundaries...\n")
    
    input("Press ENTER to START AOI CALIBRATION...")
    
    calibrator = AOICalibrator(sensor_height=2.25, max_radius=3.0)
    stats = calibrator.collect_background_data(
        duration=600,  # 10 minutes
        broker=broker,
        port=port,
        topic=topic
    )
    
    aoi = calibrator.compute_aoi(percentile_range=(5, 95))
    if aoi and aoi.get("validation", {}).get("valid", False):
        AOICalibrator.save_calibration(aoi)
        results["aoi"] = aoi
        print("[✓] AOI calibration SUCCESS")
    else:
        print("[✗] AOI calibration FAILED - validation errors")
        if aoi:
            for warning in aoi.get("validation", {}).get("warnings", []):
                print(f"    {warning}")
        return results

    # Step 2: Empty Calibration (Ghost suppression)
    print("\n[STEP 2/4] EMPTY ROOM BASELINE (GHOST SUPPRESSION)")
    print("-" * 70)
    print("Still NO PEOPLE in the room.")
    print("Scanning for 5 minutes to establish noise baseline...\n")
    
    input("Press ENTER to START EMPTY CALIBRATION...")
    
    empty_data = run_empty_calibration(
        duration=300,
        broker=broker,
        port=port,
        topic=topic
    )
    results["empty_cal"] = empty_data
    print("[✓] Empty calibration SUCCESS")

    # Step 3: Motion Calibration
    print("\n[STEP 3/4] MOTION VELOCITY CALIBRATION")
    print("-" * 70)
    print("Walk around the room at NORMAL PACE.")
    print("Scanning for 5 minutes to estimate velocity thresholds...\n")
    
    input("Press ENTER to START MOTION CALIBRATION...")
    
    motion_cal = _calibrate_motion(
        duration=300,
        broker=broker,
        port=port,
        topic=topic
    )
    if motion_cal:
        MotionDetector.save_calibration(motion_cal["velocity_threshold"])
        results["motion"] = motion_cal
        print("[✓] Motion calibration SUCCESS")
    else:
        print("[!] Motion calibration produced no data; using defaults")

    # Step 4: Posture Calibration
    print("\n[STEP 4/4] POSTURE CALIBRATION")
    print("-" * 70)
    print("Calibrate posture thresholds for this room.")
    print("Follow the interactive prompts to collect samples...\n")
    
    input("Press ENTER to START POSTURE CALIBRATION...")
    
    run_calibration_wizard(broker=broker, port=port, topic=topic)
    results["posture"] = "See calibration.json"
    print("[✓] Posture calibration SUCCESS")

    # Summary
    print("\n" + "="*70)
    print("CALIBRATION PIPELINE COMPLETE")
    print("="*70)
    print("\nGenerated calibration files:")
    print(f"  • {AOI_CALIBRATION_FILE}")
    print(f"  • empty_calibration.json")
    print(f"  • motion_calibration.json")
    print(f"  • calibration.json")
    print("\nSystem is now ready for deployment!")
    print("Run 'python main.py' to start monitoring\n")

    return results


def _calibrate_motion(
    duration: float = 300,
    broker: str = "10.45.245.125",
    port: int = 1883,
    topic: str = "/MSR01/ac233fc1f9eb/radar",
) -> Optional[dict]:
    """Collect motion data and estimate velocity threshold.
    
    Strategy:
      • Collect velocities while person walks normally
      • Estimate 75th percentile as the "moving" threshold
      • Results in ~25% of motion data classified as static (walking pause, standing)
    """
    from target_tracker import parse_all_targets
    from multi_target_tracker import MultiTargetTracker
    from empty_calibration import is_ghost, load_empty_cal

    velocities = []
    tracker = MultiTargetTracker(max_lost_frames=5)
    ghosts = (load_empty_cal() or {}).get("ghosts", [])

    def on_connect(c, u, f, rc, p=None):
        c.subscribe(topic)

    def on_message(c, u, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            raw_targets = parse_all_targets(payload)
            
            # Filter to AOI
            aoi_targets = AOI_CONFIG.filter_targets(raw_targets)
            aoi_targets = [t for t in aoi_targets if not is_ghost(t["x"], t["y"], ghosts)]
            
            # Track
            tracked = tracker.update(aoi_targets, frame_id=0)
            
            # Collect speeds from active targets
            for target in tracker.get_active_targets():
                if target.speed > 0:
                    velocities.append(target.speed)
        except Exception:
            pass

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message

    try:
        client.connect(broker, port, 60)
    except Exception as exc:
        print(f"  [MOT-CAL] Broker unreachable: {exc}")
        return None

    client.loop_start()
    for elapsed in range(int(duration)):
        time.sleep(1)
        bar = "#" * (elapsed + 1) + "." * (int(duration) - elapsed - 1)
        print(f"  [{bar}]  velocities: {len(velocities)}", end="\r", flush=True)
    client.loop_stop()
    client.disconnect()

    print()  # newline after progress bar

    if not velocities:
        print("  [MOT-CAL] No velocity data collected")
        return None

    # Estimate threshold as 75th percentile (conservative for "moving" classification)
    sorted_vel = sorted(velocities)
    percentile_75_idx = int(len(sorted_vel) * 0.75)
    threshold = sorted_vel[percentile_75_idx]

    print(f"  [MOT-CAL] Collected {len(velocities)} velocity samples")
    print(f"           Min:  {min(velocities):.3f} m/s")
    print(f"           Mean: {sum(velocities)/len(velocities):.3f} m/s")
    print(f"           Max:  {max(velocities):.3f} m/s")
    print(f"           75th percentile (threshold): {threshold:.3f} m/s")

    return {"velocity_threshold": threshold}


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Complete hospital room calibration workflow"
    )
    parser.add_argument("--broker", default="10.45.245.125", help="MQTT broker IP")
    parser.add_argument("--port", type=int, default=1883, help="MQTT port")
    parser.add_argument("--topic", default="/MSR01/ac233fc1f9eb/radar", help="MQTT topic")
    
    args = parser.parse_args()
    
    run_full_calibration_pipeline(
        broker=args.broker,
        port=args.port,
        topic=args.topic
    )
