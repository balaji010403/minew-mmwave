"""multi_target_tracker.py – Track multiple targets simultaneously with unique IDs.

Maintains independent tracking state for each detected target:
  • Unique persistent ID (assignment via nearest-neighbor matching)
  • Position history (raw + smoothed)
  • Velocity calculation (from smoothed positions)
  • Loss tracking (temporary target disappearances)
  • Timestamp for age calculation

Key differences from single-target TargetTracker:
  • Processes ALL targets in AOI, not just the primary
  • ID persistence across frames using centroid-based association
  • Per-target motion history for velocity & posture classification
"""

import time
from dataclasses import dataclass, field
from typing import Optional

from motion_history import MotionHistory


@dataclass
class TrackedTarget:
    """State for one tracked target."""
    target_id: str                      # Unique identifier (assigned by tracker)
    x: float
    y: float
    z: float
    velocity_x: float = 0.0            # m/s (3D Euclidean velocity)
    velocity_y: float = 0.0
    velocity_z: float = 0.0
    speed: float = 0.0                 # m/s (magnitude of velocity)
    motion_history: MotionHistory = field(default_factory=lambda: MotionHistory(window=10))
    lost_frames: int = 0               # Frames since last detection
    first_detected_time: float = field(default_factory=time.time)
    last_update_time: float = field(default_factory=time.time)
    
    # State from other modules (updated during processing)
    posture: Optional[str] = None      # 'standing', 'sitting', 'lying'
    motion_status: str = 'unknown'     # 'static', 'moving'
    is_falling: bool = False           # Fall alert flag
    fall_confidence: float = 0.0       # 0.0-1.0

    def age_seconds(self) -> float:
        """Time since first detection."""
        return time.time() - self.first_detected_time
    
    def is_lost(self, max_lost: int) -> bool:
        """True if target has been lost for max_lost consecutive frames."""
        return self.lost_frames >= max_lost


class MultiTargetTracker:
    """Tracks multiple targets with persistent IDs and per-target histories."""

    def __init__(self, max_lost_frames: int = 5, max_targets: int = 10,
                 velocity_smoothing_window: int = 3):
        """
        Parameters
        ----------
        max_lost_frames : int
            Number of frames a target can be missing before removal
        max_targets : int
            Maximum number of simultaneous targets to track
        velocity_smoothing_window : int
            Number of frames to smooth velocity calculation
        """
        self.max_lost_frames = max_lost_frames
        self.max_targets = max_targets
        self.velocity_smoothing = velocity_smoothing_window
        
        self._targets: dict[str, TrackedTarget] = {}  # ID → TrackedTarget
        self._next_id_counter: int = 1

    # ──────────────────────────────────────────────────────────────────────────
    # Main Interface
    # ──────────────────────────────────────────────────────────────────────────

    def update(self, detected_targets: list[dict], frame_id: int) -> list[TrackedTarget]:
        """Update tracker state and return current tracked targets.
        
        Parameters
        ----------
        detected_targets : list[dict]
            Targets from this frame, each with {'x', 'y', 'z'} (already filtered to AOI)
        frame_id : int
            Frame number for logging
            
        Returns
        -------
        list[TrackedTarget]
            All currently tracked targets (including some with lost_frames > 0)
        """
        # Mark all targets as lost initially (will be un-lost by associations)
        for target in self._targets.values():
            target.lost_frames += 1

        # Associate detected targets to existing tracks (or create new ones)
        self._associate_targets(detected_targets)

        # Remove targets that have been lost too long
        self._prune_lost_targets()

        return list(self._targets.values())

    def get_active_targets(self) -> list[TrackedTarget]:
        """Return only targets that have been detected in current frame."""
        return [t for t in self._targets.values() if t.lost_frames == 0]

    def get_all_targets(self) -> list[TrackedTarget]:
        """Return all tracked targets including recently lost ones."""
        return list(self._targets.values())

    def reset(self) -> None:
        """Clear all tracking state."""
        self._targets.clear()
        self._next_id_counter = 1

    # ──────────────────────────────────────────────────────────────────────────
    # Core Association Algorithm
    # ──────────────────────────────────────────────────────────────────────────

    def _associate_targets(self, detected: list[dict]) -> None:
        """Associate detected targets to existing tracks using nearest-neighbor.
        
        Strategy:
          1. For each detected target, find closest existing track
          2. Update that track with new position
          3. Create new tracks for unassociated detections
          4. Use association distance threshold to prevent spurious matches
        """
        # Association parameters (tuned for mmWave characteristics)
        MAX_ASSOCIATION_DISTANCE = 0.5  # metres; closest track must be < 0.5m away
        
        detected_copy = list(detected)
        used_ids = set()

        # Greedy nearest-neighbor: for each existing track, find closest detection
        for target_id, target in list(self._targets.items()):
            if not detected_copy:
                break

            # Find closest detection to this track
            closest_idx = -1
            closest_dist = MAX_ASSOCIATION_DISTANCE
            
            for i, det in enumerate(detected_copy):
                dist = self._euclidean_distance(
                    target.x, target.y, target.z, det["x"], det["y"], det["z"]
                )
                if dist < closest_dist:
                    closest_dist = dist
                    closest_idx = i

            # If we found a close match, update the track
            if closest_idx >= 0:
                det = detected_copy.pop(closest_idx)
                self._update_tracked_target(target, det)
                used_ids.add(target_id)

        # Remaining detections become new targets
        for det in detected_copy:
            if len(self._targets) < self.max_targets:
                self._create_new_target(det)

    def _update_tracked_target(self, target: TrackedTarget, detection: dict) -> None:
        """Update tracked target with new detection."""
        # Update position
        prev_x, prev_y, prev_z = target.x, target.y, target.z
        target.x = detection["x"]
        target.y = detection["y"]
        target.z = detection["z"]
        target.lost_frames = 0
        
        # Add to motion history
        target.motion_history.push(target.x, target.y, target.z)
        
        # Calculate velocity (from smoothed position to smoothed position)
        if target.motion_history.size >= 2:
            dt = time.time() - target.last_update_time
            if dt > 0:
                smoothed = target.motion_history.smoothed()
                prev_smoothed = self._get_previous_smoothed(target.motion_history)
                
                if prev_smoothed and smoothed:
                    vx = (smoothed["x"] - prev_smoothed["x"]) / dt
                    vy = (smoothed["y"] - prev_smoothed["y"]) / dt
                    vz = (smoothed["z"] - prev_smoothed["z"]) / dt
                    
                    target.velocity_x = vx
                    target.velocity_y = vy
                    target.velocity_z = vz
                    target.speed = (vx**2 + vy**2 + vz**2)**0.5
        
        target.last_update_time = time.time()

    def _create_new_target(self, detection: dict) -> None:
        """Create a new tracked target."""
        new_id = f"T{self._next_id_counter:03d}"
        self._next_id_counter += 1
        
        target = TrackedTarget(
            target_id=new_id,
            x=detection["x"],
            y=detection["y"],
            z=detection["z"],
        )
        target.motion_history.push(target.x, target.y, target.z)
        self._targets[new_id] = target

    def _prune_lost_targets(self) -> None:
        """Remove targets that have been lost too long."""
        to_remove = [
            tid for tid, target in self._targets.items()
            if target.is_lost(self.max_lost_frames)
        ]
        for tid in to_remove:
            del self._targets[tid]

    # ──────────────────────────────────────────────────────────────────────────
    # Helper Methods
    # ──────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _euclidean_distance(x1: float, y1: float, z1: float,
                           x2: float, y2: float, z2: float) -> float:
        """3D Euclidean distance."""
        return ((x1 - x2)**2 + (y1 - y2)**2 + (z1 - z2)**2)**0.5

    @staticmethod
    def _get_previous_smoothed(history: MotionHistory) -> Optional[dict]:
        """Get smoothed position excluding the last frame."""
        if history.size < 2:
            return None
        zs = history.z_series()
        prev_z_avg = sum(zs[:-1]) / len(zs[:-1])
        # This is a simplification; in practice, keep separate smoothed history
        return None  # TODO: enhance MotionHistory to support this
