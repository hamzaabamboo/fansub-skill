"""Shared geometry, ASS-event and portrait-ring helpers for the portrait verification scripts.

The ring masks and probe boxes mirror compose.py's 1920x1080 layout scaled to the 1280x720 delivery frame.
"""
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

import numpy as np

from fansub_lib import WORKSPACE, Episode

OUT_W, OUT_H = 1280, 720
SCALE = 2 / 3
LIT_DISTANCE, LIT_SHARE = 60, 0.5
PROBE_HALF_WIDTH, PROBE_ABOVE, PROBE_BELOW = 45, 34, 2
POSITION = re.compile(r"\\an2\\pos\((\d+),(\d+)\)")
DIALOGUE_STYLES = ("EN", "Song")


def rate_of(ep):
    return Fraction(ep.fps).limit_denominator(1001)


def first_frame(ms, rate):
    return math.ceil(ms * rate / 1000)


def frame_at(seconds, rate):
    return first_frame(round(seconds * 100) * 10, rate)


def clock_seconds(stamp):
    return sum(float(x) * m for x, m in zip(stamp.split(":"), (3600, 60, 1)))


def episode_context(ep_dir):
    ep = Episode(ep_dir)
    layout = json.loads((ep.build / "layout/layout.json").read_text(encoding="utf-8"))
    mapping = json.loads((ep.build / "telops/states_map.json").read_text(encoding="utf-8"))
    return ep, layout, str(mapping["episode"])


def end_card_spans(ep):
    rows = (line.split("\t") for line in (ep.build / "telops/telops_en.tsv").read_text(encoding="utf-8").splitlines() if line)
    return [(float(r[0]), float(r[1])) for r in rows if r[6] == "card"]


def cast_colours(layout):
    return {k: np.array([int(v["colour"][i:i + 2], 16) for i in (1, 3, 5)]) for k, v in layout["heads"].items()}


def ring_masks(layout):
    bubble = layout["bubble"]
    yy, xx = np.mgrid[0:OUT_H, 0:OUT_W]
    out = {}
    for zone, z in bubble["zones"].items():
        fit = min(1, z["pitch"] / 232)
        radius = (bubble["circle"][2] - bubble["ring"] / 2) * fit
        out[zone] = [(abs(np.hypot(xx - (z["x"] + i * z["pitch"] + bubble["size"][0] / 2) * SCALE, yy - z["y"] * SCALE) - radius * SCALE) <= 2) & (yy < z["y"] * SCALE) for i in range(4)]
    return out


def lit_portraits(frame, rings, order, colour):
    return {name for j, name in enumerate(order) if np.mean(np.linalg.norm(frame[rings[j]].astype(float) - colour[name], axis=1) < LIT_DISTANCE) > LIT_SHARE}


def dialogue_events(ass_path):
    events = []
    for line in Path(ass_path).read_text(encoding="utf-8").splitlines():
        if line.startswith("Dialogue:"):
            f = line.split(",", 9)
            pos = POSITION.search(f[9])
            if f[3] in DIALOGUE_STYLES and pos:
                events.append({"start": clock_seconds(f[1]), "end": clock_seconds(f[2]), "name": f[4], "x": int(pos[1]), "y": int(pos[2])})
    return events


def probe_box(x, y):
    return (round((x - PROBE_HALF_WIDTH) * SCALE), round((y - PROBE_ABOVE) * SCALE), round((x + PROBE_HALF_WIDTH) * SCALE), round((y - PROBE_BELOW) * SCALE))


def voices_of(value):
    return {value} if isinstance(value, str) else set(value or ())


def composer_path(ep):
    configured = ep.cfg.get("composer")
    return WORKSPACE / configured if configured else Path(__file__).resolve().parents[1] / "compose.py"
