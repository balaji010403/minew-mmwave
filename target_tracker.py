"""target_tracker.py – Parse radar payloads and lock onto a single target.

Steps on every frame:
  1. Parse all (x, y, z) coordinate strings from the MQTT payload.
  2. Filter to targets inside the AOI (area_of_interest.py).
  3. Suppress known ghost/noise clusters (empty_calibration.py).
  4. Cap at max_targets (default 4).
  5. Select the single primary target using a continuity-aware strategy.
  6. Maintain identity across frames with a lost-frame counter.
"""

from typing import Optional

from area_of_interest import AOI_CONFIG
from empty_calibration import load_empty_cal, is_ghost


def parse_coord_string(coord_str: str) -> dict:
    """Convert '(2.4m,1.5m,2.7m)' → {'x': 2.4, 'y': 1.5, 'z': 2.7}."""
    cleaned = coord_str.replace("(", "").replace(")", "").replace("m", "")
    x, y, z = map(float, cleaned.split(","))
    return {"x": x, "y": y, "z": z}


def parse_all_targets(payload: dict) -> list[dict]:
    """Return all parsed target dicts from a radar payload (no filtering)."""
    radar_block = payload.get("radar", {})
    coords = radar_block.get("coord", {})
    if not coords:
        return []

    targets = []
    for target_id, coord_str in coords.items():
        try:
            parsed = parse_coord_string(coord_str)
            parsed["id"] = target_id
            targets.append(parsed)
        except Exception:
            continue
    return targets


class TargetTracker:
    """Filters, selects and locks onto the primary target across frames."""

    def __init__(self, max_lost_frames: int = 5) -> None:
        self.max_lost_frames = max_lost_frames
        self._lost_count: int = 0
        self._primary: Optional[dict] = None

        # Load ghost baseline once at startup
        empty_data = load_empty_cal()
        self._ghosts: list[dict] = empty_data["ghosts"] if empty_data else []
        if self._ghosts:
            print(f"[TRACKER] Ghost suppression active — {len(self._ghosts)} cluster(s) loaded.")
        else:
            print("[TRACKER] No ghost baseline loaded.")

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def update(self, payload: dict) -> Optional[dict]:
        """Process one MQTT frame and return the selected target or None."""
        raw_targets = parse_all_targets(payload)

        # 1. AOI filter + ghost suppression + max-target cap
        filtered = AOI_CONFIG.filter_targets(raw_targets)
        filtered = [t for t in filtered if not is_ghost(t["x"], t["y"], self._ghosts)]

        if not filtered:
            self._lost_count += 1
            if self._lost_count >= self.max_lost_frames:
                self._primary = None
            return None

        self._lost_count = 0
        selected = self._select(filtered)
        self._primary = selected
        return selected

    @property
    def primary(self) -> Optional[dict]:
        return self._primary

    def reset(self) -> None:
        self._primary = None
        self._lost_count = 0

    # ------------------------------------------------------------------
    # Selection strategy
    # ------------------------------------------------------------------

    def _select(self, targets: list[dict]) -> dict:
        """Continuity-aware selection: prefer the target nearest the last
        known position within 1.5 m, otherwise fall back to highest Z."""
        if self._primary is None:
            return max(targets, key=lambda t: t["z"])

        CONTINUITY_RADIUS = 1.5
        px, py = self._primary["x"], self._primary["y"]

        def xy_dist(t: dict) -> float:
            return ((t["x"] - px) ** 2 + (t["y"] - py) ** 2) ** 0.5

        nearest = min(targets, key=xy_dist)
        if xy_dist(nearest) <= CONTINUITY_RADIUS:
            return nearest

        return max(targets, key=lambda t: t["z"])
