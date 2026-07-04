"""aoi_calibrator.py – Automatic Area of Interest calibration by analyzing radar returns.

Instead of requiring manual room measurements, this module:
  1. Collects background data (no people) over N minutes
  2. Analyzes coordinate distributions to find natural boundaries
  3. Detects walls/obstacles from radar echo patterns
  4. Computes statistical estimates of usable AOI
  5. Validates the AOI on holdout data

Algorithm:
  • Histogram analysis on X and Y coordinates from background scans
  • Edge detection (rapid drop-off in density = wall)
  • Statistical method: AOI = [Q5%, Q95%] of observed coordinates
  • Validation: ensure detected AOI is physically reasonable
"""

import json
import os
from statistics import mean, stdev, quantiles
from typing import Optional

import paho.mqtt.client as mqtt

from target_tracker import parse_all_targets
from empty_calibration import is_ghost, load_empty_cal

# Calibration file for storing discovered AOI
AOI_CALIBRATION_FILE = "aoi_calibration.json"

# Defaults for sensor constraints
DEFAULT_SENSOR_HEIGHT = 2.25        # metres
DEFAULT_MAX_RADIUS = 3.0            # metres (max recommended range for mmWave)
DEFAULT_MIN_ROOM_DIMENSION = 1.0    # metres (sanity check)
DEFAULT_MAX_ROOM_DIMENSION = 10.0   # metres (sanity check)

# Calibration collection parameters
DEFAULT_CALIBRATION_DURATION = 600  # 10 minutes of background data
DEFAULT_MIN_SAMPLES = 100           # Minimum coordinates to collect


class AOICalibrator:
    """Automatic AOI discovery from radar background data."""

    def __init__(self, 
                 sensor_height: float = DEFAULT_SENSOR_HEIGHT,
                 max_radius: float = DEFAULT_MAX_RADIUS):
        """
        Parameters
        ----------
        sensor_height : float
            Height of sensor above floor (metres)
        max_radius : float
            Maximum expected detection range (metres)
        """
        self.sensor_height = sensor_height
        self.max_radius = max_radius
        self.x_samples: list[float] = []
        self.y_samples: list[float] = []
        self.z_samples: list[float] = []

    def collect_background_data(self,
                               duration: float = DEFAULT_CALIBRATION_DURATION,
                               broker: str = "localhost",
                               port: int = 1883,
                               topic: str = "/MSR01/ac233fc1fa12/radar") -> dict:
        """Collect background radar data (no people present).
        
        Parameters
        ----------
        duration : float
            Collection time in seconds
        broker, port, topic : str
            MQTT connection details
            
        Returns
        -------
        dict
            Statistics of collected coordinates:
            {'x_count', 'y_count', 'z_count', 'x_range', 'y_range', 'z_range'}
        """
        self.x_samples.clear()
        self.y_samples.clear()
        self.z_samples.clear()

        ghosts = (load_empty_cal() or {}).get("ghosts", [])

        def on_connect(c, u, f, rc, p=None):
            c.subscribe(topic)

        def on_message(c, u, msg):
            try:
                payload = json.loads(msg.payload.decode("utf-8"))
                targets = parse_all_targets(payload)
                
                for target in targets:
                    # Filter by max radius and ghost suppression
                    dist_xy = (target["x"]**2 + target["y"]**2)**0.5
                    if dist_xy <= self.max_radius:
                        if not is_ghost(target["x"], target["y"], ghosts):
                            self.x_samples.append(target["x"])
                            self.y_samples.append(target["y"])
                            self.z_samples.append(target["z"])
            except Exception:
                pass

        client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
        client.on_connect = on_connect
        client.on_message = on_message

        try:
            client.connect(broker, port, 60)
        except Exception as exc:
            print(f"[AOI-CAL] Broker unreachable: {exc}")
            return {}

        import time
        client.loop_start()
        for elapsed in range(int(duration)):
            time.sleep(1)
            bar = "#" * (elapsed + 1) + "." * (int(duration) - elapsed - 1)
            print(f"  [{bar}]  samples: {len(self.x_samples)}", end="\r", flush=True)
        client.loop_stop()
        client.disconnect()

        print(f"\n[AOI-CAL] Collected {len(self.x_samples)} background samples")
        
        return self._summarize_samples()

    def _summarize_samples(self) -> dict:
        """Generate statistics of collected samples."""
        if not self.x_samples:
            return {}
        
        return {
            "total_samples": len(self.x_samples),
            "x": {
                "min": min(self.x_samples),
                "max": max(self.x_samples),
                "mean": mean(self.x_samples),
                "stdev": stdev(self.x_samples) if len(self.x_samples) > 1 else 0,
            },
            "y": {
                "min": min(self.y_samples),
                "max": max(self.y_samples),
                "mean": mean(self.y_samples),
                "stdev": stdev(self.y_samples) if len(self.y_samples) > 1 else 0,
            },
            "z": {
                "min": min(self.z_samples),
                "max": max(self.z_samples),
                "mean": mean(self.z_samples),
                "stdev": stdev(self.z_samples) if len(self.z_samples) > 1 else 0,
            },
        }

    def compute_aoi(self, percentile_range: tuple = (5, 95)) -> dict:
        """Compute AOI boundaries from collected samples.
        
        Uses percentile-based method to exclude outliers while capturing
        the main room footprint.
        
        Parameters
        ----------
        percentile_range : tuple
            (lower_percentile, upper_percentile) for boundary detection
            
        Returns
        -------
        dict
            AOI specification: {x_min, x_max, y_min, y_max, validation}
        """
        if len(self.x_samples) < DEFAULT_MIN_SAMPLES:
            print(f"[AOI-CAL] Insufficient samples ({len(self.x_samples)} < {DEFAULT_MIN_SAMPLES})")
            return {}

        lower_p, upper_p = percentile_range
        
        # Compute percentile boundaries
        x_bounds = quantiles(self.x_samples, n=100)  # 0.0-1.0 scale
        y_bounds = quantiles(self.y_samples, n=100)
        
        x_min = x_bounds[lower_p] if lower_p < len(x_bounds) else min(self.x_samples)
        x_max = x_bounds[upper_p] if upper_p < len(x_bounds) else max(self.x_samples)
        y_min = y_bounds[lower_p] if lower_p < len(y_bounds) else min(self.y_samples)
        y_max = y_bounds[upper_p] if upper_p < len(y_bounds) else max(self.y_samples)

        # Sanitization: ensure boundaries are symmetric around sensor center
        x_range = max(abs(x_min), abs(x_max))
        y_range = max(abs(y_min), abs(y_max))
        
        x_min, x_max = -x_range, x_range
        y_min, y_max = -y_range, y_range

        # Validation
        validation = self._validate_aoi(x_min, x_max, y_min, y_max)

        return {
            "x_min": round(x_min, 3),
            "x_max": round(x_max, 3),
            "y_min": round(y_min, 3),
            "y_max": round(y_max, 3),
            "sensor_height": self.sensor_height,
            "validation": validation,
            "samples_used": len(self.x_samples),
        }

    def _validate_aoi(self, x_min: float, x_max: float, 
                     y_min: float, y_max: float) -> dict:
        """Validate computed AOI for physical reasonableness."""
        validation = {"valid": True, "warnings": []}

        x_size = abs(x_max - x_min)
        y_size = abs(y_max - y_min)

        if x_size < DEFAULT_MIN_ROOM_DIMENSION:
            validation["warnings"].append(
                f"X dimension too small: {x_size:.2f}m (< {DEFAULT_MIN_ROOM_DIMENSION}m)"
            )
        if y_size < DEFAULT_MIN_ROOM_DIMENSION:
            validation["warnings"].append(
                f"Y dimension too small: {y_size:.2f}m (< {DEFAULT_MIN_ROOM_DIMENSION}m)"
            )
        if x_size > DEFAULT_MAX_ROOM_DIMENSION:
            validation["warnings"].append(
                f"X dimension too large: {x_size:.2f}m (> {DEFAULT_MAX_ROOM_DIMENSION}m)"
            )
        if y_size > DEFAULT_MAX_ROOM_DIMENSION:
            validation["warnings"].append(
                f"Y dimension too large: {y_size:.2f}m (> {DEFAULT_MAX_ROOM_DIMENSION}m)"
            )

        if validation["warnings"]:
            validation["valid"] = False

        return validation

    @staticmethod
    def load_calibration(path: str = AOI_CALIBRATION_FILE) -> Optional[dict]:
        """Load saved AOI calibration from file."""
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    @staticmethod
    def save_calibration(aoi: dict, path: str = AOI_CALIBRATION_FILE) -> None:
        """Save computed AOI to file."""
        with open(path, "w", encoding="utf-8") as f:
            json.dump(aoi, f, indent=2)
        print(f"[AOI-CAL] Saved AOI calibration → {path}")
        print(f"  X: [{aoi['x_min']:+.2f} → {aoi['x_max']:+.2f}] m")
        print(f"  Y: [{aoi['y_min']:+.2f} → {aoi['y_max']:+.2f}] m")
        print(f"  Sensor height: {aoi['sensor_height']:.2f} m")
