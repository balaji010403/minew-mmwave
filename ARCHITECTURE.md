# System Architecture & File Organization

## Data Flow Diagram

```
MQTT Broker (Sensor Publishes)
    ↓
mqtt_receiver.py (Connection handler)
    ↓
main.py::_on_frame()
    ↓
target_tracker.py::parse_all_targets() (Extract coordinates)
    ├─→ Raw targets list
    ↓
area_of_interest.py::AOI.filter_targets() (Filter by room bounds)
    ├─→ Loads AOI from aoi_calibration.json
    ├─→ AOI_CONFIG singleton
    ↓
empty_calibration.py::is_ghost() (Remove noise)
    ├─→ Loads ghost clusters from empty_calibration.json
    ↓
multi_target_tracker.py::update() (Multi-target association)
    ├─→ Nearest-neighbor association to existing tracks
    ├─→ Create new TrackedTarget for unassociated detections
    ├─→ Return list of TrackedTarget objects
    ↓
Per-target processing:
    ├─→ motion_detector.py::classify_motion() → motion_status
    ├─→ motion_history.py::push() → smoothed position
    ├─→ posture_classifier.py::update() → posture
    ├─→ fall_detector.py::update() → is_falling
    ↓
metrics_collector.py::record_frame()
    ├─→ Accumulate frame statistics
    ├─→ Write to monitoring_metrics.csv
    ↓
main.py::_print_frame_summary() (Console output)
    ↓
main.py::_print_target_details() (Per-target display)
```

## Module Organization

### Core Sensor Processing
```
mqtt_receiver.py
├── MQTTReceiver class
├── Connects to MQTT broker
└── Calls frame_callback for each message

target_tracker.py
├── parse_coord_string()
├── parse_all_targets()
└── TargetTracker class (LEGACY - kept for compatibility)

area_of_interest.py (MODIFIED)
├── AOI class
│   ├── contains(x, y)
│   ├── filter_targets()
│   └── from_calibration() ← NEW
└── AOI_CONFIG singleton (loaded from aoi_calibration.json)

empty_calibration.py
├── run_empty_calibration()
├── load_empty_cal()
└── is_ghost(x, y, ghosts)
```

### Multi-Target Pipeline (NEW)
```
multi_target_tracker.py ← NEW
├── TrackedTarget dataclass
│   ├── target_id, x, y, z
│   ├── velocity_x, velocity_y, velocity_z, speed
│   ├── motion_history: MotionHistory
│   ├── posture, motion_status
│   ├── is_falling, fall_confidence
│   └── Methods: age_seconds(), is_lost()
│
└── MultiTargetTracker class
    ├── __init__(max_lost_frames, max_targets, velocity_smoothing_window)
    ├── update() → List[TrackedTarget]
    ├── get_active_targets() → List[TrackedTarget]
    ├── get_all_targets() → List[TrackedTarget]
    ├── _associate_targets() [Hungarian-like algorithm]
    ├── _update_tracked_target()
    ├── _create_new_target()
    ├── _prune_lost_targets()
    └── _euclidean_distance()

motion_history.py (UNCHANGED)
├── MotionHistory class
├── push(x, y, z)
├── smoothed() → Dict
├── latest_z() → float
└── previous_smoothed_z() → float
```

### Motion & Posture (ENHANCED)
```
motion_detector.py ← NEW
├── MotionDetector class
├── classify_motion(target) → 'static' | 'moving'
├── get_confidence(target) → float (0.0-1.0)
├── _load_calibrated_thresholds()
└── save_calibration()

posture_classifier.py (UNCHANGED)
├── PostureClassifier class
├── classify(raw_z, all_aoi_targets) → str
├── update(raw_z, all_aoi_targets) → str
├── transition property
├── Methods: standing_min, sitting_min, lying_spread_min

fall_detector.py (UNCHANGED)
├── FallDetector class
├── update() → bool (is_falling)
├── Tracks fall_candidate_frames
└── Requires N consecutive low-Z frames to confirm
```

### Calibration System (ENHANCED)
```
calibration_pipeline.py ← NEW
├── run_full_calibration_pipeline()
│   ├── AOI calibration (10 min)
│   ├── Empty calibration (5 min)
│   ├── Motion calibration (5 min)
│   └── Posture calibration (5 min)
└── _calibrate_motion()

aoi_calibrator.py ← NEW
├── AOICalibrator class
├── collect_background_data() → Dict
├── _summarize_samples() → Dict
├── compute_aoi() → Dict (with validation)
├── _validate_aoi() → Dict (warnings)
├── load_calibration()
└── save_calibration()

calibration.py (EXISTING)
├── collect_samples_for_posture()
├── run_calibration_wizard()
├── load_calibration()
└── save_calibration()

empty_calibration.py (EXISTING)
├── run_empty_calibration()
├── load_empty_cal()
└── is_ghost()
```

### Monitoring & Metrics (NEW)
```
metrics_collector.py ← NEW
├── FrameMetrics dataclass
│   ├── frame_id, timestamp
│   ├── detected_targets, aoi_targets
│   ├── moving_targets, static_targets
│   ├── fall_alerts
│   ├── posture_standing, _sitting, _lying, _unknown
│   └── processing_time_ms
│
├── SessionMetrics dataclass
│   ├── session_start, session_duration_minutes
│   ├── total_frames
│   ├── avg_detected_per_frame
│   ├── avg_moving_per_frame
│   ├── max_simultaneous_targets
│   ├── total_fall_alerts
│   └── false_alarm_rate, detection_sensitivity
│
└── MetricsCollector class
    ├── record_frame(FrameMetrics)
    ├── get_session_summary() → SessionMetrics
    ├── export_summary()
    └── print_summary()
```

### Main Orchestration
```
main.py (REFACTORED)
├── Global instances:
│   ├── _multi_tracker: MultiTargetTracker
│   ├── _motion_detector: MotionDetector
│   ├── _posture_classifier: PostureClassifier
│   ├── _fall_detectors: Dict[target_id → FallDetector]
│   └── _metrics_collector: MetricsCollector
│
├── _on_frame(payload) [Per-frame callback]
│   ├── Parse raw targets
│   ├── AOI filter
│   ├── Multi-track
│   ├── Motion classify
│   ├── Posture classify
│   ├── Fall detect
│   ├── Collect metrics
│   └── Print output
│
├── _print_frame_summary()
├── _print_target_details()
├── run_detection()
└── main() [CLI dispatcher]
    ├── "detect" → run_detection()
    ├── "calibrate_full" → run_full_calibration_pipeline()
    ├── "empty_cal" → run_empty_calibration()
    ├── "posture_cal" → run_calibration_wizard()
    └── "metrics" → _metrics_collector.print_summary()
```

## Calibration File Structure

### aoi_calibration.json (GENERATED)
```json
{
  "x_min": -1.2,
  "x_max": 1.2,
  "y_min": -1.5,
  "y_max": 1.5,
  "sensor_height": 2.25,
  "max_targets": 10,
  "validation": {
    "valid": true,
    "warnings": []
  },
  "samples_used": 2847
}
```

### motion_calibration.json (GENERATED)
```json
{
  "velocity_threshold": 0.18
}
```

### calibration.json (EXISTING - Posture)
```json
{
  "standing_floor_h": 1.65,
  "sitting_floor_h": 0.85,
  "lying_floor_h": 0.15,
  "lying_spread": 0.35,
  "sensor_height": 2.25
}
```

### empty_calibration.json (EXISTING - Ghost Suppression)
```json
{
  "ghosts": [
    {"x": 0.05, "y": -0.12, "tolerance": 0.1},
    {"x": -0.08, "y": 0.15, "tolerance": 0.12}
  ]
}
```

## Data Output Formats

### monitoring_metrics.csv (Per-Frame)
```csv
frame_id,timestamp,detected_targets,aoi_targets,moving_targets,static_targets,fall_alerts,posture_standing,posture_sitting,posture_lying,posture_unknown,avg_confidence_fall,processing_time_ms,notes
1,2026-07-04T10:30:00,3,3,1,2,0,2,1,0,0,0.0,23.4,
2,2026-07-04T10:30:01,3,3,1,2,0,2,1,0,0,0.0,21.1,
3,2026-07-04T10:30:02,4,3,1,2,1,1,1,1,0,0.5,34.7,Fall Alert
...
```

### metrics_summary.json (Session Aggregate)
```json
{
  "session_start": "2026-07-04T10:30:00",
  "session_duration_minutes": 45.5,
  "total_frames": 2730,
  "avg_detected_per_frame": 1.8,
  "avg_moving_per_frame": 0.3,
  "max_simultaneous_targets": 4,
  "total_fall_alerts": 2,
  "false_alarm_rate": 0.0,
  "detection_sensitivity": 0.0
}
```

## Class Relationships

```
TrackedTarget (dataclass)
├── has: MotionHistory instance
├── computed: velocity, speed
└── updated by: MultiTargetTracker

MultiTargetTracker
├── manages: Dict[target_id → TrackedTarget]
├── associates: with _euclidean_distance()
└── outputs: List[TrackedTarget] per frame

MotionDetector
├── reads: TrackedTarget.speed
└── outputs: motion_status per target

PostureClassifier
├── reads: smoothed Z from MotionHistory
├── reads: all AOI targets for spread
└── outputs: posture string per target

FallDetector
├── reads: floor_height, transition
├── maintains: _candidate_frames counter
└── outputs: is_falling boolean per target

MetricsCollector
├── accumulates: FrameMetrics per frame
├── computes: SessionMetrics aggregate
└── exports: CSV + JSON
```

## Execution Flow

```
CLI (main.py)
    ↓
[Check mode argument]
    ├─→ "detect" → run_detection()
    ├─→ "calibrate_full" → run_full_calibration_pipeline()
    │   ├─→ AOICalibrator.collect_background_data()
    │   ├─→ AOICalibrator.compute_aoi()
    │   ├─→ run_empty_calibration()
    │   ├─→ _calibrate_motion()
    │   └─→ run_calibration_wizard()
    │
    └─→ "detect" → run_detection()
        ├─→ Load calibration files
        ├─→ Initialize pipeline instances
        ├─→ MQTTReceiver.connect_and_loop()
        │   ├─→ For each MQTT message:
        │   │   └─→ _on_frame(payload)
        │   │       ├─→ Parse + filter + track
        │   │       ├─→ Detect motion/posture/falls
        │   │       ├─→ Collect metrics
        │   │       └─→ Print + Log
        │   │
        │   └─→ KeyboardInterrupt → shutdown
        │
        └─→ Export metrics summary
```

## File Size & Complexity

| File | Lines | Purpose | Complexity |
|------|-------|---------|-----------|
| multi_target_tracker.py | 290 | Multi-target tracking | HIGH |
| aoi_calibrator.py | 270 | Auto-calibration | HIGH |
| calibration_pipeline.py | 240 | Calibration orchestration | MEDIUM |
| motion_detector.py | 80 | Motion classification | LOW |
| metrics_collector.py | 160 | Performance monitoring | MEDIUM |
| main.py | 180 | Pipeline orchestration | MEDIUM |
| area_of_interest.py | 90 | AOI management | LOW |

Total new/modified: ~1300 lines of production code

## Dependencies

### External Libraries
- `paho-mqtt` - MQTT client (existing)
- `json` - Configuration serialization (stdlib)
- `csv` - Metrics export (stdlib)
- `dataclasses` - Type hints (stdlib, Python 3.7+)
- `statistics` - Percentile calculations (stdlib)
- `time` - Timestamps (stdlib)

### Internal Modules
- All existing modules remain compatible
- New modules integrate cleanly with existing pipeline
- No breaking changes to existing APIs

