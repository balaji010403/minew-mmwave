"""area_of_interest.py – Define and enforce the monitored floor area.

The sensor is ceiling-mounted at the centre of the room.
All coordinates are relative to the sensor's projection on the floor:
  X-axis  →  room width   (left / right)
  Y-axis  →  room length  (front / back)
  Z-axis  →  height above floor  (used by posture / fall logic)

AOI Configuration:
  • Dynamically loaded from aoi_calibration.json if present (auto-discovered)
  • Falls back to defaults if calibration unavailable
  • Defaults: Room 1.80 m × 2.10 m, sensor at 2.10 m

Maximum number of people tracked simultaneously: 10 (expandable)
"""

import json
import os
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
    max_targets: int = 10         # discard frames reporting more than this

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

    @classmethod
    def from_calibration(cls, cal_file: str = "aoi_calibration.json") -> "AOI":
        """Load AOI from calibration file if available, else use defaults."""
        if os.path.exists(cal_file):
            try:
                with open(cal_file, "r", encoding="utf-8") as f:
                    cal = json.load(f)
                aoi = cls(
                    x_min=float(cal.get("x_min", -0.90)),
                    x_max=float(cal.get("x_max", 0.90)),
                    y_min=float(cal.get("y_min", -1.05)),
                    y_max=float(cal.get("y_max", 1.05)),
                    sensor_height=float(cal.get("sensor_height", 2.10)),
                    max_targets=int(cal.get("max_targets", 10)),
                )
                print(f"[AOI] Loaded calibration from {cal_file}")
                return aoi
            except Exception as e:
                print(f"[AOI] Failed to load calibration ({e}), using defaults")
        return cls()


# Singleton used by all modules — import this directly.
# Loaded from calibration file if available, otherwise uses defaults.
AOI_CONFIG = AOI.from_calibration()
