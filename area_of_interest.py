"""area_of_interest.py – Define and enforce the monitored floor area.

The sensor is ceiling-mounted at the centre of the room.
All coordinates are relative to the sensor's projection on the floor:
  X-axis  →  room width   (left / right)
  Y-axis  →  room length  (front / back)
  Z-axis  →  height above floor  (used by posture / fall logic)

Physical room dimensions (set these to match your deployment):
  Room length : 2.10 m   → Y spans  -1.05 m  to  +1.05 m
  Room width  : 1.80 m   → X spans  -0.90 m  to  +0.90 m

Sensor installation height:
  2.10 m above the floor  (used as a sanity-check upper bound on Z)

Maximum number of people tracked simultaneously: 4
"""

from dataclasses import dataclass
from typing import Optional

# -----------------------------------------------------------------------
# Area of Interest definition
# -----------------------------------------------------------------------

@dataclass
class AOI:
    """Axis-aligned rectangular area of interest on the floor plane."""
    x_min: float = -0.90   # metres  (half of 1.80 m width)
    x_max: float =  0.90
    y_min: float = -1.05   # metres  (half of 2.10 m length)
    y_max: float =  1.05
    sensor_height: float = 2.10   # metres above floor
    max_targets: int = 4          # discard frames reporting more than this

    def contains(self, x: float, y: float) -> bool:
        """Return True when (x, y) falls inside the rectangle."""
        return self.x_min <= x <= self.x_max and self.y_min <= y <= self.y_max

    def filter_targets(self, targets: list[dict]) -> list[dict]:
        """Keep only targets inside the AOI, up to max_targets.

        Targets are sorted by Z descending (tallest first) before the
        cap is applied so that the most likely real people are kept.
        """
        inside = [t for t in targets if self.contains(t["x"], t["y"])]
        inside.sort(key=lambda t: t["z"], reverse=True)
        return inside[: self.max_targets]

    def summary(self) -> str:
        return (
            f"AOI  X[{self.x_min:+.2f} → {self.x_max:+.2f}]m  "
            f"Y[{self.y_min:+.2f} → {self.y_max:+.2f}]m  "
            f"sensor_height={self.sensor_height:.2f}m  "
            f"max_targets={self.max_targets}"
        )


# Singleton used by all modules — import this directly.
AOI_CONFIG = AOI()
