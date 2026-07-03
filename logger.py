"""logger.py – Save raw MQTT frames to a newline-delimited JSON log file."""

import json
import os
from datetime import datetime

LOG_FILE = "mqtt_frames.log"


def log_frame(payload: dict, log_file: str = LOG_FILE) -> None:
    """Append a single decoded MQTT payload to the log file with a local timestamp."""
    entry = {
        "logged_at": datetime.now().isoformat(timespec="milliseconds"),
        "payload": payload,
    }
    with open(log_file, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def load_frames(log_file: str = LOG_FILE) -> list[dict]:
    """Read all logged frames back from disk. Returns an empty list if the file is missing."""
    if not os.path.exists(log_file):
        return []
    frames = []
    with open(log_file, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    frames.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return frames
