"""metrics_collector.py – Track system performance metrics for production monitoring.

Collects statistics on:
  • Detection rates and coverage
  • Fall detection accuracy and false alarm rates
  • Multi-target tracking performance
  • Motion classification consistency
  • System latency and resource usage
  
Outputs to CSV for analysis and database export.
"""

import csv
import json
import os
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Optional

METRICS_CSV_FILE = "monitoring_metrics.csv"
METRICS_SUMMARY_FILE = "metrics_summary.json"


@dataclass
class FrameMetrics:
    """Metrics collected per frame."""
    frame_id: int
    timestamp: str
    detected_targets: int              # Raw detections from sensor
    aoi_targets: int                   # After AOI filtering
    moving_targets: int                # Motion status = 'moving'
    static_targets: int                # Motion status = 'static'
    fall_alerts: int                   # Frames with fall detection
    posture_standing: int              # Count by posture
    posture_sitting: int
    posture_lying: int
    posture_unknown: int
    avg_confidence_fall: float = 0.0   # Average fall confidence in frame
    processing_time_ms: float = 0.0    # Frame processing latency
    notes: str = ""                    # Additional observations


@dataclass
class SessionMetrics:
    """Aggregated metrics for a monitoring session."""
    session_start: str
    session_duration_minutes: float
    total_frames: int
    avg_detected_per_frame: float
    avg_moving_per_frame: float
    max_simultaneous_targets: int
    total_fall_alerts: int
    false_alarm_rate: float = 0.0      # If ground truth available
    detection_sensitivity: float = 0.0 # If ground truth available


class MetricsCollector:
    """Accumulate and export monitoring session metrics."""

    def __init__(self, output_csv: str = METRICS_CSV_FILE):
        self.output_csv = output_csv
        self.frame_metrics: list[FrameMetrics] = []
        self.session_start = datetime.now()
        self.max_targets_seen = 0
        
        # CSV header
        self._ensure_csv_header()

    def _ensure_csv_header(self) -> None:
        """Create CSV file with header if it doesn't exist."""
        if os.path.exists(self.output_csv):
            return
        
        try:
            with open(self.output_csv, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=self._get_field_names())
                writer.writeheader()
        except Exception as e:
            print(f"[MET] Failed to create CSV header: {e}")

    @staticmethod
    def _get_field_names() -> list[str]:
        """Get CSV column names from FrameMetrics dataclass."""
        return list(asdict(FrameMetrics(
            frame_id=0, timestamp="", detected_targets=0, aoi_targets=0,
            moving_targets=0, static_targets=0, fall_alerts=0,
            posture_standing=0, posture_sitting=0, posture_lying=0,
            posture_unknown=0
        )).keys())

    def record_frame(self, metrics: FrameMetrics) -> None:
        """Record metrics for one frame and append to CSV.
        
        Parameters
        ----------
        metrics : FrameMetrics
            Frame statistics to record
        """
        self.frame_metrics.append(metrics)
        self.max_targets_seen = max(
            self.max_targets_seen,
            metrics.detected_targets
        )

        # Append to CSV
        try:
            with open(self.output_csv, "a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=self._get_field_names())
                writer.writerow(asdict(metrics))
        except Exception as e:
            print(f"[MET] Failed to write CSV row: {e}")

    def get_session_summary(self) -> SessionMetrics:
        """Compute session-level aggregates."""
        if not self.frame_metrics:
            return None

        elapsed = (datetime.now() - self.session_start).total_seconds() / 60.0
        
        detected_per_frame = [m.detected_targets for m in self.frame_metrics]
        moving_per_frame = [m.moving_targets for m in self.frame_metrics]
        fall_alerts_total = sum(m.fall_alerts for m in self.frame_metrics)

        return SessionMetrics(
            session_start=self.session_start.isoformat(),
            session_duration_minutes=elapsed,
            total_frames=len(self.frame_metrics),
            avg_detected_per_frame=(
                sum(detected_per_frame) / len(detected_per_frame)
                if detected_per_frame else 0
            ),
            avg_moving_per_frame=(
                sum(moving_per_frame) / len(moving_per_frame)
                if moving_per_frame else 0
            ),
            max_simultaneous_targets=self.max_targets_seen,
            total_fall_alerts=fall_alerts_total,
        )

    def export_summary(self, output_json: str = METRICS_SUMMARY_FILE) -> None:
        """Export session summary to JSON file."""
        summary = self.get_session_summary()
        if not summary:
            print("[MET] No metrics to export")
            return

        try:
            with open(output_json, "w", encoding="utf-8") as f:
                json.dump(asdict(summary), f, indent=2)
            print(f"[MET] Exported summary → {output_json}")
        except Exception as e:
            print(f"[MET] Failed to export summary: {e}")

    def print_summary(self) -> None:
        """Print session summary to console."""
        summary = self.get_session_summary()
        if not summary:
            print("[MET] No metrics collected")
            return

        print("\n" + "="*60)
        print("MONITORING SESSION SUMMARY")
        print("="*60)
        print(f"Start time:                {summary.session_start}")
        print(f"Duration:                  {summary.session_duration_minutes:.1f} minutes")
        print(f"Total frames:              {summary.total_frames}")
        print(f"Avg detected per frame:    {summary.avg_detected_per_frame:.2f}")
        print(f"Avg moving per frame:      {summary.avg_moving_per_frame:.2f}")
        print(f"Max simultaneous targets:  {summary.max_simultaneous_targets}")
        print(f"Total fall alerts:         {summary.total_fall_alerts}")
        if summary.false_alarm_rate > 0:
            print(f"False alarm rate:          {summary.false_alarm_rate*100:.1f}%")
        if summary.detection_sensitivity > 0:
            print(f"Detection sensitivity:     {summary.detection_sensitivity*100:.1f}%")
        print("="*60 + "\n")
