"""motion_history.py – Rolling window of smoothed target coordinates.

Stores the last N frames for a single locked-on target and exposes
simple moving-average smoothing so downstream modules work with
noise-reduced values rather than raw radar readings.
"""

from collections import deque
from typing import Optional


# How many frames to keep in the rolling window (≈ 5 s at 1 frame/s)
DEFAULT_WINDOW = 10


class MotionHistory:
    """Maintains a fixed-size sliding window of (x, y, z) samples."""

    def __init__(self, window: int = DEFAULT_WINDOW) -> None:
        self.window = window
        self._xs: deque[float] = deque(maxlen=window)
        self._ys: deque[float] = deque(maxlen=window)
        self._zs: deque[float] = deque(maxlen=window)

    # ------------------------------------------------------------------
    # Mutation
    # ------------------------------------------------------------------

    def push(self, x: float, y: float, z: float) -> None:
        """Add a new raw coordinate sample to the history."""
        self._xs.append(x)
        self._ys.append(y)
        self._zs.append(z)

    def clear(self) -> None:
        """Reset all stored samples (e.g. when the tracked target is lost)."""
        self._xs.clear()
        self._ys.clear()
        self._zs.clear()

    # ------------------------------------------------------------------
    # Read-only accessors
    # ------------------------------------------------------------------

    @property
    def size(self) -> int:
        return len(self._zs)

    @property
    def is_empty(self) -> bool:
        return self.size == 0

    def smoothed(self) -> Optional[dict]:
        """Return the moving-average position, or None if no data yet."""
        if self.is_empty:
            return None
        return {
            "x": sum(self._xs) / len(self._xs),
            "y": sum(self._ys) / len(self._ys),
            "z": sum(self._zs) / len(self._zs),
        }

    def latest_z(self) -> Optional[float]:
        """Return the most recent raw Z value, or None if empty."""
        if self.is_empty:
            return None
        return self._zs[-1]

    def previous_smoothed_z(self) -> Optional[float]:
        """Return the moving-average Z of all samples *except* the last one.

        Useful for computing the inter-frame delta without the current sample
        distorting the reference baseline.
        """
        if len(self._zs) < 2:
            return None
        prior = list(self._zs)[:-1]
        return sum(prior) / len(prior)

    def z_series(self) -> list[float]:
        """Return a copy of the raw Z history, oldest first."""
        return list(self._zs)
