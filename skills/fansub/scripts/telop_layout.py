"""Fit captions by rendering them through libass and measuring the ink. Library of telop_signs.py."""
import hashlib
import re
from pathlib import Path

import numpy as np

from fansub_lib import colour_rgb
from telop_measure import ring

POSITION = re.compile(r"\\pos\((-?[\d.]+),(-?[\d.]+)\)")
SIZE = re.compile(r"\\fs[\d.]+")
FRAME = (12, 12, 1908, 1068)


def source_rect(measure, time, box, palette, width, parts=1, duration=0):
    def sample(t, box, palette, width, parts, duration):
        img, ox, oy = measure.crop(t, *box, 12)
        colors = [colour_rgb(tag) for tag in palette if tag]
        stable = parts == 1 and duration >= 1.96 and box[2] >= 720 and colors[0].min() >= 150 and np.ptp(colors[0]) <= 30
        frames = [img]
        if parts > 1:
            frames = [measure.crop(t + delta, *box, 12)[0] for delta in (-0.70, 0.63)]
            frames.append(img)
            matching = [np.logical_or.reduce([np.abs(frame - color).max(2) <= 20 for color in colors[:parts]])
                        for frame in frames]
            fill = np.logical_and.reduce(matching)
            rows = np.flatnonzero(fill.sum(1) >= max(12, box[2] // 50))
            if not rows.size:
                return None
            runs = np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
            line = max(runs, key=len)
            fill[:line[0]], fill[line[-1]+1:] = False, False
        elif stable:
            frames.extend(measure.crop(t + delta, *box, 12)[0] for delta in (-0.92, -0.57, 0.63, 0.97))
            fill = np.logical_and.reduce([np.abs(frame - colors[0]).max(2) <= 20 for frame in frames])
        else:
            fill = np.abs(img - colors[0]).max(2) <= 24
        x, y, w, h = box
        if fill.sum() < max(10, h * w * 0.008):
            return None
        body = fill & ring(fill, (1, 2))
        if len(colors) > parts:
            outline_frames = frames if stable else [img]
            surround = np.logical_or.reduce([
                np.logical_and.reduce([np.abs(frame - c).max(2) <= 26 for frame in outline_frames])
                for c in colors[parts:]
            ])
            body |= surround & ring(fill, range(1, max(4, min(16, width + 7))))
        rows = np.flatnonzero(body.sum(1) >= max(3, w // 125))
        cols = np.flatnonzero(body.sum(0) >= max(3, h // 33))
        if rows.size < 5 or cols.size < 10:
            return None
        return [int(x - ox + cols[0]), int(y - oy + rows[0]),
                int(x - ox + cols[-1] + 1), int(y - oy + rows[-1] + 1)]

    return measure.cached(f"layout-{SOURCE_REVISION}", sample, time, box, palette, width, parts, duration)


SOURCE_REVISION = hashlib.sha1(Path(__file__).read_bytes().split(b"def setting(", 1)[0]).hexdigest()[:10]


def setting(events, x, y, size):
    out = []
    for event in events:
        if "text" not in event:
            out.append(event)
            continue
        tags = POSITION.sub(lambda _: f"\\pos({x},{y})", event["tags"], count=1)
        tags = SIZE.sub(lambda _: f"\\fs{size}", tags, count=1)
        out.append({**event, "tags": tags})
    return out


def raster_offsets(raster, events, size):
    box = raster.bounds(setting(events, 960, 540, size))
    if box is None:
        raise ValueError("No visible telop ink")
    return tuple(p - base for p, base in zip(box, (960, 540, 960, 540)))


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]



def occupied(sign, current):
    if sign is current or sign["end"] <= current["start"] or current["end"] <= sign["start"]:
        return None
    qa = sign["qa"]
    if qa["replace"]:
        x, y, w, h = qa["box"]
        return x, y, x + w, y + h
    return qa.get("layout_target")


def place(raster, sign, target, mode, avoid_top=0, blockers=()):
    qa = sign["qa"]
    x0, y0, x1, y1 = target
    ideal = (x0 + x1) / 2
    gap = 4 if mode == "beside" else 0
    size_before = round(qa["size"])
    old_l, old_t, old_r, old_b = raster_offsets(raster, sign["events"], size_before)
    span = max(x1 - x0, old_r - old_l), max(y1 - y0, old_b - old_t)

    def fit(size, side):
        l, t, r, b = raster_offsets(raster, sign["events"], size)
        x = round(ideal - (l + r) / 2)
        if mode == "box":
            y = round((y0 + y1 - t - b) / 2)
            bounds = (x0, y0, x1, y1)
        else:
            if r - l > span[0] or b - t > span[1]:
                return None
            y = y0 - gap - b if side == "above" else y1 + gap - t
            bounds = FRAME[0], max(avoid_top, FRAME[1]), FRAME[2], FRAME[3]
        box = (x + l, y + t, x + r, y + b)
        if box[0] < bounds[0] or box[1] < bounds[1] or box[2] > bounds[2] or box[3] > bounds[3]:
            return None
        if any(overlaps(box, other) for other in blockers):
            return None
        return x, y, box

    def largest(side):
        if mode == "box":
            low, high = 1, max(160, size_before * 2)
        else:
            low = min(36, size_before)
            high = size_before
        best = None
        while low <= high:
            size = (low + high) // 2
            result = fit(size, side)
            if result:
                best = (size, *result)
                low = size + 1
            else:
                high = size - 1
        return best

    found = largest("above")
    if found is None and mode == "beside":
        found = largest("below")
    if found is None:
        return False
    size, x, y, box = found
    sign["events"] = setting(sign["events"], x, y, size)
    qa.update({"pos": [x, y], "size": size, "rendered_box": box,
               "layout": {"target": target, "mode": mode, "gap": gap}})
    return True
