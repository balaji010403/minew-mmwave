"""fall_detector.py – Detect falls from smoothed motion history.

A fall is flagged when ALL three conditions are true in the same frame:

  1. The inter-frame Z drop exceeds DROP_THRESHOLD (sudden downward
     movement, not a gradual sit-down).
  2. The current smoothed Z is at or below LOW_Z_MAX (person is now low).
  3. The posture transitioned FROM standing or sitting (not already lying).

A confirmation counter requires the low-Z condition to persist for
CONFIRM_FRAMES consecutive frames before the alert is raised.  This
suppresses single-frame noise spikes.
"""

from typing import Optional

# --- Defaults (can be overridden by calibration) -----------------------
DEFAULT_DROP_THRESHOLD = 0.7    # metres drop in one inter-frame interval
DEFAULT_LOW_Z_MAX = 1.4         # metres; below this = person is on floor
DEFAULT_CONFIRM_FRAMES = 2      # how many consecutive low frames to confirm


class FallDetector:
    """Stateful fall detector.  Call update() once per frame."""

    def __init__(
        self,
        drop_threshold: float = DEFAULT_DROP_THRESHOLD,
        low_z_max: float = DEFAULT_LOW_Z_MAX,
        confirm_frames: int = DEFAULT_CONFIRM_FRAMES,
    ) -> None:
        self.drop_threshold = drop_threshold
        self.low_z_max = low_z_max
        self.confirm_frames = confirm_frames

        self._candidate_frames: int = 0   # consecutive low frames seen
        self._alert_active: bool = False  # True once confirmed

    # ------------------------------------------------------------------
    # Main interface
    # ------------------------------------------------------------------

    def update(
        self,
        current_floor_h: float,
        previous_floor_h: Optional[float],
        transition: Optional[str],
    ) -> bool:
        """Evaluate one frame.

        Parameters
        ----------
        current_floor_h  : floor height of the current frame (metres)
        previous_floor_h : floor height of the previous frame (or None)
        transition       : posture transition string, e.g. 'standing→lying'

        Returns
        -------
        True if a fall is confirmed this frame, False otherwise.
        """
        # Compute drop (0 when no previous frame)
        drop = (previous_floor_h - current_floor_h) if previous_floor_h is not None else 0.0

        # A frame counts as a fall candidate when:
        #   • the initial trigger: big drop AND low Z AND came from upright, OR
        #   • continuation: we're already counting AND the person stays low
        already_counting = self._candidate_frames > 0
        initial_trigger = (
            drop >= self.drop_threshold
            and current_floor_h <= self.low_z_max
            and self._came_from_upright(transition)
        )
        continuation = already_counting and current_floor_h <= self.low_z_max

        is_candidate = initial_trigger or continuation

        if is_candidate:
            self._candidate_frames += 1
        else:
            # Reset the counter if the person is back up
            if current_floor_h > self.low_z_max:
                self._candidate_frames = 0
                self._alert_active = False

        # Confirm after enough consecutive candidate frames
        if self._candidate_frames >= self.confirm_frames and not self._alert_active:
            self._alert_active = True
            return True

        return False

    @property
    def alert_active(self) -> bool:
        """True while the person remains in a post-fall low position."""
        return self._alert_active

    def reset(self) -> None:
        """Clear state (e.g. when tracked target changes)."""
        self._candidate_frames = 0
        self._alert_active = False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _came_from_upright(transition: Optional[str]) -> bool:
        """Return True if the transition indicates the person was upright before."""
        if transition is None:
            # No recorded transition yet – allow the drop alone to flag a candidate
            return True
        upright_origins = ("standing→", "sitting→")
        return any(transition.startswith(o) for o in upright_origins)
