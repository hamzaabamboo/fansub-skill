"""Uniform optical gap between a caption and curved or stepped source lettering. Library of telop_layout.py and gate_layout.py."""
import numpy as np

from fansub_lib import colour_rgb
from telop_layout import FRAME, overlaps, raster_offsets, setting
from telop_measure import ring

MARGIN = 12


def source_edge(measure, time, box, palette, target):
    def sample(time, box, palette, target):
        frames = [measure.crop(time + delta, *box, 12) for delta in (-0.69, 0, 0.66)]
        rgb = np.stack([frame[0] for frame in frames])
        colors = [colour_rgb(c) for c in palette if c]
        fill = (np.abs(rgb - colors[0]).max(3) < 22).all(0)
        outlines = np.logical_or.reduce([
            (np.abs(rgb - color).max(3) < 23).all(0) for color in colors[1:]
        ])
        body = fill | (outlines & ring(fill, range(1, 12)))
        _, ox, oy = frames[1]
        x, y = box[0] - ox, box[1] - oy
        origin = target[1] - 5
        body[:max(0, origin - y)] = False
        rows = body.argmax(0) + y - origin
        full = np.full(1920, 255, dtype=np.uint8)
        full[x:x + body.shape[1]] = np.where(body.any(0), np.clip(rows, 0, 254), 255)
        return [origin, full.tobytes().hex()]

    return measure.cached("optical-top-v1", sample, time, box, palette, target)


def gaps(raster, events, contour):
    origin, row_hex = contour
    source = np.frombuffer(bytes.fromhex(row_hex), dtype=np.uint8).astype(int)
    lower_edge = raster.bottom_edge(events)
    valid = (source != 255) & (lower_edge >= 0)
    return origin + source[valid] - lower_edge[valid]


def place_optical(raster, sign, blockers):
    qa = sign["qa"]
    contour = qa.pop("optical_top", None)
    layout = qa.get("layout")
    if contour is None or not layout or qa["rendered_box"][3] > layout["target"][1]:
        return
    left, top, right, _ = layout["target"]
    requested = qa["size"]
    best = None
    for size in range(requested, round(requested * 0.85) - 1, -1):
        l, _, r, b = raster_offsets(raster, sign["events"], size)
        x = round((left + right - l - r) / 2)
        y = top - MARGIN - b
        clearance = gaps(raster, setting(sign["events"], x, y, size), contour)
        if not len(clearance):
            continue
        shift = int(clearance.min()) - MARGIN
        y += shift
        events = setting(sign["events"], x, y, size)
        ink = raster.bounds(events)
        if not ink or ink[0] < FRAME[0] or ink[1] < FRAME[1] or ink[2] > FRAME[2] or ink[3] > FRAME[3]:
            continue
        if ink[2] - ink[0] > right - left or any(overlaps(ink, part) for part in blockers):
            continue
        median = float(np.median(clearance - shift))
        score = median + (requested - size) / 8
        if best is None or score < best[0]:
            best = score, size, x, y, ink, events, median
    if best is not None:
        _, size, x, y, ink, sign["events"], median = best
        qa.update({"size": size, "pos": [x, y], "rendered_box": ink})
        layout.update({"source_edge": contour, "median_gap": median, "gap": MARGIN})
