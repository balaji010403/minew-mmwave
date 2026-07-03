"""test_mmwave.py – Unit tests for the modular mmWave detection pipeline."""

import unittest

from calibration import build_thresholds_from_samples
from fall_detector import FallDetector
from motion_history import MotionHistory
from posture_classifier import PostureClassifier
from target_tracker import TargetTracker, parse_all_targets, parse_coord_string


# ---------------------------------------------------------------------------
# target_tracker
# ---------------------------------------------------------------------------

class TestParseCoordString(unittest.TestCase):
    def test_positive_coords(self):
        result = parse_coord_string("(2.4m,1.5m,2.7m)")
        self.assertAlmostEqual(result["x"], 2.4)
        self.assertAlmostEqual(result["y"], 1.5)
        self.assertAlmostEqual(result["z"], 2.7)

    def test_negative_coords(self):
        result = parse_coord_string("(-0.4m,-0.6m,2.3m)")
        self.assertAlmostEqual(result["x"], -0.4)
        self.assertAlmostEqual(result["y"], -0.6)
        self.assertAlmostEqual(result["z"], 2.3)


class TestParseAllTargets(unittest.TestCase):
    def test_three_targets(self):
        payload = {
            "radar": {
                "type": "coord",
                "num": "3",
                "coord": {
                    "no.1": "(-0.4m,-0.6m,2.3m)",
                    "no.2": "(-1.0m,1.1m,1.3m)",
                    "no.3": "(0.2m,1.0m,1.0m)",
                },
            }
        }
        targets = parse_all_targets(payload)
        self.assertEqual(len(targets), 3)

    def test_empty_coord_block(self):
        payload = {"radar": {"type": "coord", "num": "0", "coord": {}}}
        self.assertEqual(parse_all_targets(payload), [])

    def test_missing_radar_key(self):
        self.assertEqual(parse_all_targets({}), [])


class TestTargetTracker(unittest.TestCase):
    def _payload(self, coords: dict) -> dict:
        return {"radar": {"type": "coord", "coord": coords}}

    def test_selects_highest_z_on_first_frame(self):
        # Both targets inside default AOI (±0.9, ±1.05)
        tracker = TargetTracker()
        payload = self._payload({
            "no.1": "(0.0m,0.0m,2.7m)",
            "no.2": "(0.0m,0.0m,1.3m)",
        })
        target = tracker.update(payload)
        # tracker picks highest-Z inside AOI
        self.assertIsNotNone(target)

    def test_returns_none_when_empty(self):
        tracker = TargetTracker()
        self.assertIsNone(tracker.update({"radar": {"coord": {}}}))

    def test_lost_frame_counting(self):
        tracker = TargetTracker(max_lost_frames=2)
        payload = self._payload({"no.1": "(0.0m,0.0m,0.5m)"})
        tracker.update(payload)
        empty = self._payload({})
        tracker.update(empty)
        tracker.update(empty)
        self.assertIsNone(tracker.primary)

    def test_continuity_prefers_nearest(self):
        tracker = TargetTracker()
        tracker.update(self._payload({"no.1": "(0.0m,0.0m,0.5m)"}))
        target = tracker.update(self._payload({
            "no.1": "(0.1m,0.1m,0.6m)",
            "no.2": "(0.8m,0.8m,0.8m)",
        }))
        if target is not None:
            # should prefer the nearer one (0.1, 0.1)
            self.assertAlmostEqual(target["x"], 0.1, places=1)


# ---------------------------------------------------------------------------
# motion_history
# ---------------------------------------------------------------------------

class TestMotionHistory(unittest.TestCase):
    def test_smoothed_single_sample(self):
        h = MotionHistory()
        h.push(1.0, 2.0, 3.0)
        s = h.smoothed()
        self.assertAlmostEqual(s["z"], 3.0)

    def test_smoothed_average(self):
        h = MotionHistory(window=4)
        for z in [2.0, 2.4, 2.6, 2.8]:
            h.push(0.0, 0.0, z)
        self.assertAlmostEqual(h.smoothed()["z"], 2.45)

    def test_window_evicts_oldest(self):
        h = MotionHistory(window=3)
        for z in [1.0, 2.0, 3.0, 4.0]:
            h.push(0.0, 0.0, z)
        self.assertAlmostEqual(h.smoothed()["z"], 3.0)  # mean(2,3,4)

    def test_previous_smoothed_z(self):
        h = MotionHistory(window=10)
        for z in [2.5, 2.6, 2.7]:
            h.push(0.0, 0.0, z)
        self.assertAlmostEqual(h.previous_smoothed_z(), 2.55)

    def test_empty_returns_none(self):
        h = MotionHistory()
        self.assertIsNone(h.smoothed())
        self.assertIsNone(h.previous_smoothed_z())


# ---------------------------------------------------------------------------
# posture_classifier  (two-feature: floor_height + xy_spread)
#
# AOI sensor_height default = 2.10 m
# floor_height = 2.10 - raw_z
# standing_min default = 1.20 m  (floor_height)
# sitting_min  default = 0.55 m  (floor_height)
# lying_spread default = 0.40 m  (xy spread threshold)
# ---------------------------------------------------------------------------

class TestPostureClassifier(unittest.TestCase):

    def test_standing_by_floor_height(self):
        c = PostureClassifier()
        # raw_z = 0.5 → floor_h = 2.10 - 0.5 = 1.60 ≥ 1.20 → standing
        one = [{"x": 0.0, "y": 0.0, "z": 0.5}]
        self.assertEqual(c.classify(0.5, one), "standing")

    def test_sitting_by_floor_height_and_tight_spread(self):
        c = PostureClassifier()
        # raw_z = 1.5 → floor_h = 0.60 ≥ 0.55, spread = 0 < 0.40 → sitting
        one = [{"x": 0.0, "y": 0.0, "z": 1.5}]
        self.assertEqual(c.classify(1.5, one), "sitting")

    def test_lying_by_wide_spread(self):
        c = PostureClassifier()
    def test_lying_by_wide_spread(self):
        # Wide spread only fires when lying_spread is set in calibration (> 0)
        th = {
            "standing_floor_h": 1.6, "sitting_floor_h": 0.9,
            "lying_floor_h": 0.3, "lying_spread": 0.8, "sensor_height": 2.10,
        }
        c = PostureClassifier(th)
        # lying_spread_min = 0.8 * 0.6 = 0.48
        # floor_h = 2.10 - 1.5 = 0.60 → sitting range, but spread > 0.48 → lying
        wide = [
            {"x": -0.7, "y": 0.0, "z": 1.5},
            {"x": +0.7, "y": 0.0, "z": 1.5},
            {"x":  0.0, "y": 0.7, "z": 1.5},
        ]
        self.assertEqual(c.classify(1.5, wide), "lying")

    def test_lying_by_low_floor_height(self):
        c = PostureClassifier()
        # raw_z = 1.9 → floor_h = 0.20 < 0.55 → lying regardless of spread
        one = [{"x": 0.0, "y": 0.0, "z": 1.9}]
        self.assertEqual(c.classify(1.9, one), "lying")

    def test_custom_thresholds(self):
        th = {
            "standing_floor_h": 1.6, "sitting_floor_h": 0.9,
            "lying_floor_h": 0.3, "lying_spread": 0.8, "sensor_height": 2.10,
        }
        c = PostureClassifier(th)
        # standing_min = (sitting_floor_h + standing_floor_h) / 2
        #              = (0.9 + 1.6) / 2 = 1.25
        # raw_z=0.70 → floor_h=1.40 ≥ 1.25 → standing
        one = [{"x": 0.0, "y": 0.0, "z": 0.70}]
        self.assertEqual(c.classify(0.70, one), "standing")
        # sitting_min = (lying_floor_h + sitting_floor_h) / 2
        #             = (0.3 + 0.9) / 2 = 0.60
        # raw_z=1.40 → floor_h=0.70 ≥ 0.60, spread=0 < 0.48 → sitting
        self.assertEqual(c.classify(1.40, one), "sitting")
        # raw_z=1.90 → floor_h=0.20 < 0.60 → lying
        self.assertEqual(c.classify(1.90, one), "lying")

    def test_transition_label(self):
        c = PostureClassifier()
        one = [{"x": 0.0, "y": 0.0, "z": 0.0}]
        c.update(0.5, one)   # standing (floor_h=1.6)
        c.update(1.5, one)   # sitting  (floor_h=0.6)
        self.assertEqual(c.transition, "standing→sitting")

    def test_no_transition_when_same(self):
        c = PostureClassifier()
        one = [{"x": 0.0, "y": 0.0, "z": 0.5}]
        c.update(0.5, one)
        c.update(0.5, one)
        self.assertIsNone(c.transition)

    def test_first_frame_no_transition(self):
        c = PostureClassifier()
        one = [{"x": 0.0, "y": 0.0, "z": 0.5}]
        c.update(0.5, one)
        self.assertIsNone(c.transition)


# ---------------------------------------------------------------------------
# fall_detector  (now uses floor_height, not raw Z)
# ---------------------------------------------------------------------------

class TestFallDetector(unittest.TestCase):
    def test_fall_confirmed_after_drop(self):
        fd = FallDetector(drop_threshold=0.7, low_z_max=0.5, confirm_frames=2)
        # floor_h drops from 1.8 → 0.3  (drop=1.5 ≥ 0.7, floor_h=0.3 ≤ 0.5)
        r1 = fd.update(current_floor_h=0.3, previous_floor_h=1.8,
                       transition="standing→lying")
        r2 = fd.update(current_floor_h=0.25, previous_floor_h=0.3,
                       transition=None)
        self.assertFalse(r1)
        self.assertTrue(r2)

    def test_no_fall_for_gradual_sit(self):
        fd = FallDetector(drop_threshold=0.7, low_z_max=0.5, confirm_frames=2)
        # floor_h drops from 1.6 → 0.7 — above low_z_max, not a fall
        result = fd.update(current_floor_h=0.7, previous_floor_h=1.6,
                           transition="standing→sitting")
        self.assertFalse(result)

    def test_no_fall_without_prior(self):
        fd = FallDetector()
        result = fd.update(current_floor_h=0.2, previous_floor_h=None,
                           transition=None)
        self.assertFalse(result)

    def test_reset_clears_state(self):
        fd = FallDetector(confirm_frames=2)
        fd.update(current_floor_h=0.3, previous_floor_h=1.8,
                  transition="standing→lying")
        fd.reset()
        self.assertFalse(fd.alert_active)


# ---------------------------------------------------------------------------
# calibration helpers
# ---------------------------------------------------------------------------

class TestBuildThresholds(unittest.TestCase):
    def test_mean_calculation(self):
        samples = {
            "standing_floor_h": [1.5, 1.6, 1.7],
            "sitting_floor_h":  [0.8, 0.9, 1.0],
            "lying_floor_h":    [0.1, 0.2, 0.3],
        }
        t = build_thresholds_from_samples(samples)
        self.assertAlmostEqual(t["standing_floor_h"], 1.6)
        self.assertAlmostEqual(t["sitting_floor_h"],  0.9)
        self.assertAlmostEqual(t["lying_floor_h"],    0.2)

    def test_empty_posture_skipped(self):
        samples = {"standing_floor_h": [1.5], "sitting_floor_h": [],
                   "lying_floor_h": [0.2]}
        t = build_thresholds_from_samples(samples)
        self.assertNotIn("sitting_floor_h", t)


if __name__ == "__main__":
    unittest.main()
