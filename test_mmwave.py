import unittest

import mmwave


class MmWaveDetectionTests(unittest.TestCase):
    def test_classify_posture_from_payload(self):
        payload = {
            "radar": {
                "type": "coord",
                "num": "10",
                "coord": {
                    "no.1": "(2.4m,1.5m,2.7m)",
                    "no.2": "(-0.5m,2.7m,2.6m)",
                    "no.3": "(2.4m,-0.4m,2.7m)",
                },
            }
        }

        target = mmwave.extract_primary_target(payload)
        posture = mmwave.classify_posture(target["z"])

        self.assertEqual(posture, "standing")

    def test_detect_fall_from_height_drop(self):
        previous = {"z": 2.4}
        current = {"z": 1.2}

        self.assertTrue(mmwave.detect_fall(previous, current))

    def test_extract_primary_target_uses_single_person_like_height(self):
        payload = {
            "radar": {
                "type": "coord",
                "num": "5",
                "coord": {
                    "no.1": "(-0.6m,0.2m,0.2m)",
                    "no.2": "(-0.4m,0.1m,2.4m)",
                    "no.3": "(0.5m,0.3m,4.8m)",
                },
            }
        }

        target = mmwave.extract_primary_target(payload)

        self.assertEqual(target["id"], "no.2")
        self.assertEqual(target["z"], 2.4)

    def test_build_thresholds_from_samples(self):
        samples = {
            "standing": [2.5, 2.6, 2.7],
            "sitting": [1.6, 1.7, 1.8],
            "lying": [1.1, 1.2, 1.3],
        }

        thresholds = mmwave.build_thresholds_from_samples(samples)

        self.assertEqual(thresholds["standing"], 2.6)
        self.assertEqual(thresholds["sitting"], 1.7)
        self.assertEqual(thresholds["lying"], 1.2)

    def test_default_broker_settings_use_localhost(self):
        broker, brokers = mmwave.get_broker_settings()

        self.assertEqual(broker, "localhost")
        self.assertIn("localhost", brokers)

    def test_classify_posture_with_calibration(self):
        thresholds = {"standing": 2.2, "sitting": 1.5, "lying": 1.2}

        self.assertEqual(mmwave.classify_posture_with_thresholds(2.4, thresholds), "standing")
        self.assertEqual(mmwave.classify_posture_with_thresholds(1.7, thresholds), "sitting")
        self.assertEqual(mmwave.classify_posture_with_thresholds(1.1, thresholds), "lying")


if __name__ == "__main__":
    unittest.main()
