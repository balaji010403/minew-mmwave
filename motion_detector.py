"""motion_detector.py – Classify targets as static vs moving based on velocity thresholds.

Velocity thresholds are derived from calibration data rather than fixed constants.
A target is classified as:
  • 'static': speed ≤ velocity_threshold
  • 'moving': speed > velocity_threshold
"""

import json
import os
from typing import Optional

# Default thresholds (fallback when calibration is unavailable)
DEFAULT_VELOCITY_THRESHOLD = 0.15      # m/s (roughly 5.4 cm/s)
DEFAULT_VELOCITY_SMOOTH_SAMPLES = 5    # Frames to average for velocity smoothing

MOTION_CALIBRATION_FILE = "motion_calibration.json"


class MotionDetector:
    """Classify targets as static or moving based on calibrated velocity thresholds."""

    def __init__(self, velocity_threshold: Optional[float] = None,
                 smooth_samples: int = DEFAULT_VELOCITY_SMOOTH_SAMPLES):
        """
        Parameters
        ----------
        velocity_threshold : float, optional
            Speed threshold in m/s. If None, use DEFAULT_VELOCITY_THRESHOLD.
        smooth_samples : int
            Number of frames to average for velocity smoothing.
        """
        self.velocity_threshold = velocity_threshold or DEFAULT_VELOCITY_THRESHOLD
        self.smooth_samples = smooth_samples
        
        # Load calibrated thresholds if available
        self._load_calibrated_thresholds()

    def _load_calibrated_thresholds(self) -> None:
        """Load motion calibration from file if present."""
        if not os.path.exists(MOTION_CALIBRATION_FILE):
            return
        try:
            with open(MOTION_CALIBRATION_FILE, "r", encoding="utf-8") as f:
                cal = json.load(f)
            if "velocity_threshold" in cal:
                old_threshold = self.velocity_threshold
                self.velocity_threshold = float(cal["velocity_threshold"])
                print(f"[MOT] Loaded calibrated velocity threshold: "
                      f"{old_threshold:.3f} m/s → {self.velocity_threshold:.3f} m/s")
        except Exception as e:
            print(f"[MOT] Failed to load motion calibration: {e}")

    def classify_motion(self, target) -> str:
        """Classify target as 'static' or 'moving' based on current speed.
        
        Parameters
        ----------
        target : TrackedTarget
            Target with velocity_x, velocity_y, velocity_z set
            
        Returns
        -------
        str
            'static' if speed ≤ threshold, 'moving' if > threshold
        """
        if target.speed <= self.velocity_threshold:
            return "static"
        return "moving"

    def get_confidence(self, target) -> float:
        """Get confidence (0-1) that target is moving.
        
        Returns linear scale:
          • 0.0 if speed = 0
          • 0.5 if speed = velocity_threshold
          • 1.0 if speed ≥ 2 × velocity_threshold
        """
        if target.speed <= 0:
            return 0.0
        if target.speed >= 2 * self.velocity_threshold:
            return 1.0
        return min(1.0, target.speed / (2 * self.velocity_threshold))

    @staticmethod
    def save_calibration(velocity_threshold: float, 
                        output_file: str = MOTION_CALIBRATION_FILE) -> None:
        """Save motion calibration parameters to file.
        
        Parameters
        ----------
        velocity_threshold : float
            Derived velocity threshold in m/s
        output_file : str
            Where to save the calibration
        """
        cal = {"velocity_threshold": float(velocity_threshold)}
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(cal, f, indent=2)
        print(f"[MOT] Saved motion calibration → {output_file}")
        print(f"  velocity_threshold: {velocity_threshold:.3f} m/s")
