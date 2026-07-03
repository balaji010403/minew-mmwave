"""posture_classifier.py – Classify Standing / Sitting / Lying.

Two-feature classifier
----------------------
Z alone cannot separate sitting from lying for a ceiling-mounted radar
because both postures produce similar sensor-to-target distances.

This module uses TWO features per frame:

  1. floor_height  = sensor_height_from_floor - raw_Z
                     (true height of the target above the floor)

  2. xy_spread     = mean Euclidean distance of all in-AOI targets from
                     their centroid in the X-Y plane.
                     • Standing : tight cluster  (~0 – 0.3 m)
                     • Sitting  : tight cluster  (~0 – 0.4 m)
                     • Lying    : wide spread    (> 0.4 m) because the
                       radar sees multiple reflection points along the
                       body length

Decision logic (uses calibrated thresholds when available):
  ┌─────────────────────────────────────────────────────┐
  │ floor_height ≥ standing_min            → STANDING   │
  │ floor_height ≥ sitting_min             → SITTING    │
  │   AND xy_spread < lying_spread_min                  │
  │ floor_height < sitting_min             → LYING      │
  │   OR xy_spread ≥ lying_spread_min                   │
  └─────────────────────────────────────────────────────┘

Calibrated keys in calibration.json
------------------------------------
  standing_floor_h   – mean floor height when standing  (metres)
  sitting_floor_h    – mean floor height when sitting   (metres)
  lying_floor_h      – mean floor height when lying     (metres)
  lying_spread       – mean xy_spread when lying        (metres)
  sensor_height      – height of sensor above floor     (metres)

  The thresholds used at runtime:
    standing_min  = midpoint(lying_floor_h, standing_floor_h)  * 0.75 bias
    sitting_min   = midpoint(lying_floor_h, sitting_floor_h)
    lying_spread_min = lying_spread * 0.6   (conservative)
"""

from statistics import mean
from typing import Optional

from area_of_interest import AOI_CONFIG

# ── Fallback defaults (sensor at 2.10 m, rough estimates) ───────────────────
_DEFAULT_SENSOR_H     = AOI_CONFIG.sensor_height   # 2.10 m
_DEFAULT_STANDING_MIN = 1.20   # floor_height ≥ 1.20 m  →  standing
_DEFAULT_SITTING_MIN  = 0.55   # floor_height ≥ 0.55 m  →  sitting
_DEFAULT_LYING_SPREAD = 0.40   # xy_spread   ≥ 0.40 m  →  probably lying


def _xy_spread(targets: list[dict]) -> float:
    """Mean distance of targets from their X-Y centroid.
    Returns 0.0 when fewer than 2 targets are present.
    """
    if len(targets) < 2:
        return 0.0
    cx = mean(t["x"] for t in targets)
    cy = mean(t["y"] for t in targets)
    return mean(((t["x"] - cx) ** 2 + (t["y"] - cy) ** 2) ** 0.5 for t in targets)


class PostureClassifier:
    """Two-feature posture classifier with transition tracking."""

    POSTURES = ("standing", "sitting", "lying")

    def __init__(self, thresholds: Optional[dict] = None) -> None:
        self._th: dict = thresholds or {}
        self._previous: Optional[str] = None
        self._current:  Optional[str] = None

    # ── Configuration ────────────────────────────────────────────────────────

    def update_thresholds(self, thresholds: dict) -> None:
        self._th = thresholds

    @property
    def sensor_height(self) -> float:
        return float(self._th.get("sensor_height", _DEFAULT_SENSOR_H))

    @property
    def standing_min(self) -> float:
        """Minimum floor_height to be called 'standing'."""
        if "standing_floor_h" in self._th and "sitting_floor_h" in self._th:
            # Boundary between standing and sitting
            return (self._th["sitting_floor_h"] + self._th["standing_floor_h"]) / 2.0
        return float(self._th.get("standing_min", _DEFAULT_STANDING_MIN))

    @property
    def sitting_min(self) -> float:
        """Minimum floor_height to be called 'sitting' (not lying)."""
        if "sitting_floor_h" in self._th and "lying_floor_h" in self._th:
            # Boundary between sitting and lying — sitting calibrated at 0.51,
            # lying at -0.06, so boundary = 0.225 m
            return (self._th["lying_floor_h"] + self._th["sitting_floor_h"]) / 2.0
        return float(self._th.get("sitting_min", _DEFAULT_SITTING_MIN))

    @property
    def lying_spread_min(self) -> float:
        """xy_spread above this value is treated as a lying signature.
        Returns None when lying_spread was not captured (zero or missing),
        which disables the spread check entirely so floor_height alone decides.
        """
        val = self._th.get("lying_spread", 0.0)
        if val <= 0.0:
            return None   # spread feature disabled
        return float(val) * 0.6

    # ── Classification ───────────────────────────────────────────────────────

    def classify(self, raw_z: float, all_aoi_targets: list[dict]) -> str:
        """Classify using floor height + XY spread.

        Parameters
        ----------
        raw_z           : raw Z reported by the sensor for the primary target
        all_aoi_targets : ALL targets currently inside the AOI (used for spread)
        """
        floor_h = self.sensor_height - raw_z
        spread  = _xy_spread(all_aoi_targets)

        # Standing is easy — tallest floor heights
        if floor_h >= self.standing_min:
            return "standing"

        # Below standing_min → either sitting or lying
        # Use spread ONLY when we have a valid lying_spread threshold
        spread_min = self.lying_spread_min
        if spread_min is not None and spread >= spread_min:
            return "lying"

        # Spread disabled or below threshold → decide on floor_height alone
        if floor_h >= self.sitting_min:
            return "sitting"

        return "lying"

    def update(self, raw_z: float, all_aoi_targets: list[dict]) -> str:
        """Classify, update state, return posture label."""
        self._previous = self._current
        self._current  = self.classify(raw_z, all_aoi_targets)
        return self._current

    # ── Transition helpers ───────────────────────────────────────────────────

    @property
    def current(self) -> Optional[str]:
        return self._current

    @property
    def previous(self) -> Optional[str]:
        return self._previous

    @property
    def transition(self) -> Optional[str]:
        if self._previous is None or self._current == self._previous:
            return None
        return f"{self._previous}→{self._current}"

    def reset(self) -> None:
        self._previous = None
        self._current  = None
