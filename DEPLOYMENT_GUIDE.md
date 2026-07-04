# Hospital Patient Monitoring System - Deployment & Operation Guide

## System Architecture Overview

```
Sensor Input (MQTT)
        ↓
Raw Target Detection
        ↓
AOI Filtering (Auto-calibrated boundaries)
        ↓
Ghost Suppression (Empty baseline)
        ↓
Multi-Target Tracking (Per-target IDs & histories)
        ↓
Motion Detection (Velocity-based classification)
        ↓
Posture Classification (Standing/Sitting/Lying)
        ↓
Fall Detection (Per-target monitors)
        ↓
Metrics & Alerts
        ↓
CSV Logging + Alerts
```

## Deployment Workflow

### Phase 1: First-Time Setup (30 minutes total)

Run this ONCE per hospital room installation:

```bash
# Complete automated calibration (takes ~25 minutes)
python main.py calibrate_full

# This will prompt for:
# 1. AOI Calibration (10 min) - NO PEOPLE in room
# 2. Empty Room Baseline (5 min) - NO PEOPLE in room
# 3. Motion Calibration (5 min) - WALK at normal pace
# 4. Posture Calibration (5 min) - Stand/sit/lie poses
```

**Output files created:**
- `aoi_calibration.json` - Room boundaries
- `empty_calibration.json` - Noise baseline
- `motion_calibration.json` - Velocity thresholds
- `calibration.json` - Posture thresholds

### Phase 2: Daily Operation

```bash
# Start monitoring (runs indefinitely)
python main.py

# In another terminal, check metrics anytime:
python main.py metrics
```

## Configuration Files

### 1. `aoi_calibration.json`
Automatically discovered room boundaries (percentile-based)
```json
{
  "x_min": -1.2,
  "x_max": 1.2,
  "y_min": -1.5,
  "y_max": 1.5,
  "sensor_height": 2.25,
  "samples_used": 2847
}
```

### 2. `motion_calibration.json`
Velocity threshold for "moving" classification
```json
{
  "velocity_threshold": 0.18
}
```

### 3. `calibration.json`
Posture thresholds (standing/sitting/lying)
```json
{
  "standing_floor_h": 1.65,
  "sitting_floor_h": 0.85,
  "lying_floor_h": 0.15,
  "lying_spread": 0.35,
  "sensor_height": 2.25
}
```

### 4. `empty_calibration.json`
Ghost clusters (radar noise) to suppress
```json
{
  "ghosts": [
    {"x": 0.05, "y": -0.12, "tolerance": 0.1},
    {"x": -0.08, "y": 0.15, "tolerance": 0.12}
  ]
}
```

## System Parameters & Tuning

### Hard-Coded Thresholds (in source files)
- **Max tracked targets**: 10 (configurable in `MultiTargetTracker.__init__`)
- **Sensor height**: 2.25 m (set in `aoi_calibrator.py`)
- **Max detection range**: 3.0 m (configurable in calibration)
- **Target loss tolerance**: 5 frames (configurable in `main.py`)

### Calibration-Derived Parameters
All critical thresholds are automatically derived from calibration data:
- **Velocity threshold** - 75th percentile of walking speeds
- **Posture boundaries** - Statistical midpoints from collected data
- **Room boundaries** - 5th-95th percentiles of background scans

## Performance Metrics

The system logs per-frame metrics to `monitoring_metrics.csv`:

| Column | Meaning |
|--------|---------|
| `detected_targets` | Raw detections from sensor |
| `aoi_targets` | After room boundary filtering |
| `moving_targets` | Velocity > threshold |
| `static_targets` | Velocity ≤ threshold |
| `fall_alerts` | Number of falls detected |
| `posture_*` | Count by pose classification |
| `processing_time_ms` | Frame latency |

### Session Summary (`metrics_summary.json`)
```json
{
  "total_frames": 5432,
  "session_duration_minutes": 45.5,
  "avg_detected_per_frame": 1.8,
  "avg_moving_per_frame": 0.3,
  "max_simultaneous_targets": 4,
  "total_fall_alerts": 2
}
```

## Monitoring & Alerts

### Console Output
Each frame shows:
```
[FRAME 00001]  Raw: 3  AOI: 3  Tracked: 2  Moving: 1  Static: 1
  Postures: Standing: 1 | Sitting: 1
  T001  pos: (+0.15, -0.08, 1.62m)  speed: 0.042m/s  motion: static   posture: standing   fall: 0.0%
  T002  pos: (-0.22, +0.12, 0.78m)  speed: 0.018m/s  motion: static   posture: sitting    fall: 0.0%
```

### Fall Alerts
When a fall is detected:
```
*** 1 FALL ALERT(S) ***
T003  pos: (+0.10, +0.05, 0.35m)  speed: 1.234m/s  motion: moving   posture: lying      fall: 100.0%  ⚠ FALLING
```

## Validation & Testing

### Unit Tests
```bash
# Test multi-target tracker
python -m pytest tests/test_multi_target_tracker.py -v

# Test motion detector
python -m pytest tests/test_motion_detector.py -v

# Test AOI calibration
python -m pytest tests/test_aoi_calibrator.py -v
```

### End-to-End Validation
```bash
# Simulate known scenarios
python _pipeline_test.py  # Predefined test cases
```

### Accuracy Evaluation
1. **False Alarm Rate** (FAR): Wrong fall alerts / total frames
   - Target: < 2% FAR for production
2. **Detection Sensitivity**: Detected falls / actual falls
   - Target: > 95% sensitivity
3. **Latency**: Processing time per frame
   - Target: < 100 ms

## Troubleshooting

### Issue: "No targets detected"
- Check MQTT connection: `mosquitto_sub -t /MSR01/+/radar`
- Verify sensor is powered and broadcasting
- Check network connectivity to broker

### Issue: "High false alarm rate"
- Re-run motion calibration if people are moving faster/slower than baseline
- Check posture calibration boundaries: `cat calibration.json`
- Verify AOI is correctly discovered: `cat aoi_calibration.json`

### Issue: "Targets jumping between IDs"
- Increase `max_lost_frames` in `main.py` (more tolerance for temporary gaps)
- Reduce `MAX_ASSOCIATION_DISTANCE` in `multi_target_tracker.py` (stricter matching)

### Issue: "Very slow processing"
- Check `processing_time_ms` in metrics CSV
- Reduce `max_targets` if many ghosts are being tracked
- Profile with: `python -m cProfile -s cumtime main.py`

## Production Deployment Checklist

- [ ] Sensor installed at correct height (2.25 m)
- [ ] MQTT broker configured and accessible
- [ ] Run full calibration workflow (`python main.py calibrate_full`)
- [ ] Verify all 4 calibration files exist
- [ ] Test on 5-10 live subjects, verify fall detection works
- [ ] Set up automated monitoring process (systemd/cron)
- [ ] Configure alerting (email/SMS for falls)
- [ ] Archive metrics CSV daily for trend analysis
- [ ] Document room-specific parameters for future reference

## Advanced: Custom Calibration

To recalibrate just one aspect:
```bash
python main.py empty_cal        # Re-baseline ghost suppression
python main.py posture_cal      # Re-train posture model
```

For AOI adjustment only (without full recalibration):
Edit `aoi_calibration.json` directly and restart monitoring.

## Support & Debugging

Enable verbose logging by uncommenting `print()` statements in:
- `multi_target_tracker.py` - Track ID association decisions
- `motion_detector.py` - Velocity threshold borderline cases
- `aoi_calibrator.py` - Boundary detection logic

For deep debugging, capture raw MQTT messages:
```bash
mosquitto_sub -t /MSR01/+/radar > raw_messages.txt
```

