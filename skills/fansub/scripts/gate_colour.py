"""Compare solid source ink with actual subtitle pixels from paired mpv cuts."""
import math
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from fansub_lib import colour_rgb
from telop_ink import close, mode, sample_ink

LIMIT = 6
TAG = re.compile(r"\\([13])c(&H[0-9A-F]{8}&)")


def lab(rgb):
    rgb = np.asarray(rgb) / 255
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    xyz = np.array([[0.4124564, 0.3575761, 0.1804375],
                    [0.2126729, 0.7151522, 0.0721750],
                    [0.0193339, 0.1191920, 0.9503041]]) @ linear
    x, y, z = xyz / [0.95047, 1, 1.08883]
    x, y, z = (v ** (1 / 3) if v > (6 / 29) ** 3 else v / (3 * (6 / 29) ** 2) + 4 / 29
               for v in (x, y, z))
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def ciede2000(a, b):
    l1, a1, b1 = lab(a)
    l2, a2, b2 = lab(b)
    chroma = (math.hypot(a1, b1) + math.hypot(a2, b2)) / 2
    adjust = 1.5 - 0.5 * math.sqrt(chroma ** 7 / (chroma ** 7 + 25 ** 7))
    a1, a2 = a1 * adjust, a2 * adjust
    c1, c2 = math.hypot(a1, b1), math.hypot(a2, b2)
    h1, h2 = (math.degrees(math.atan2(y, x)) % 360 for x, y in ((a1, b1), (a2, b2)))
    hue_diff = (h2 - h1 + 180) % 360 - 180 if c1 * c2 else 0
    hue_sum = h1 + h2
    hue = hue_sum / 2 if abs(h2 - h1) <= 180 else (hue_sum + 360 if hue_sum < 360 else hue_sum - 360) / 2
    if not c1 * c2:
        hue = hue_sum
    radians = math.radians
    t = (1 - 0.17 * math.cos(radians(hue - 30)) + 0.24 * math.cos(radians(2 * hue))
         + 0.32 * math.cos(radians(3 * hue + 6)) - 0.20 * math.cos(radians(4 * hue - 63)))
    l = (l1 + l2) / 2 - 50
    c = (c1 + c2) / 2
    dl = (l2 - l1) / (1 + 0.015 * l * l / math.sqrt(20 + l * l))
    dc = (c2 - c1) / (1 + 0.045 * c)
    dh = 2 * math.sqrt(c1 * c2) * math.sin(radians(hue_diff / 2)) / (1 + 0.015 * c * t)
    rt = -2 * math.sqrt(c ** 7 / (c ** 7 + 25 ** 7)) * math.sin(radians(60 * math.exp(-((hue - 275) / 25) ** 2)))
    return math.sqrt(dl * dl + dc * dc + dh * dh + rt * dc * dh)


def crop(frame, box):
    x, y, w, h = map(round, box)
    return frame[max(0, y):y + h, max(0, x):x + w]


def target_box(sign):
    qa = sign["qa"]
    if qa["replace"]:
        return qa["box"]
    x, y = qa["pos"]
    pad = math.ceil(qa["size"] * 0.2)
    width = min(1920, max(360, qa["box"][2] * 1.15) + 2 * pad)
    height = qa["size"] * 1.3 * qa["lines"]
    top = y if qa["an"] == 8 else y - height
    return (x - width / 2, top - pad, width, height + 2 * pad)


def actual_colour(img, changed, tag):
    if tag is None:
        return None
    mask = changed & close(img, colour_rgb(tag), 30)
    if mask.sum() < 5:
        return None
    core = mask & close(img, colour_rgb(tag), 8)
    rgb = mode(img[core if core.sum() >= 5 else mask])
    return tuple(map(int, rgb)) if rgb is not None else None


def render_ink(sign, render, src):
    event = next(e for e in sign["events"] if e["layer"] == 9 and "text" in e)
    tags = dict(TAG.findall(event["tags"]))
    split = [c for n, c in TAG.findall(event["text"]) if n == "1"]
    box = target_box(sign)
    img, base = crop(render, box), crop(src, box)
    changed = np.abs(img - base).max(axis=2) > 12
    if sign["qa"].get("gradient"):
        bands = [e for e in sign["events"] if e["layer"] == 9]
        outline = next(e for e in sign["events"] if e["layer"] == 8)
        edge = dict(TAG.findall(outline["tags"]))["3"]
        start_y = max(0, round(box[1]))
        fills = []
        for band in bands:
            tags = band["tags"]
            lo, hi = map(int, re.search(r"\\clip\(0,(\d+),1920,(\d+)\)", tags).groups())
            band_rows = slice(max(0, lo - start_y), max(0, hi - start_y))
            fills.append(actual_colour(img[band_rows], changed[band_rows], dict(TAG.findall(tags))["1"]))
        return fills, actual_colour(img, changed, edge)
    edge = None if re.search(r"\\bord0(?:\\|$)", event["tags"]) else tags.get("3")
    fills = split or [tags.get("1")]
    return [actual_colour(img, changed, c) for c in fills], actual_colour(img, changed, edge)


def distances(expected, actual):
    if len(expected) != len(actual):
        return [math.inf]
    return [ciede2000(a, b) if a is not None and b is not None else (0 if a == b else math.inf)
            for a, b in zip(expected, actual)]


def logo_word_dimensions(sign, render, source):
    def extent(image, changed=None):
        r, g, b = image.transpose(2, 0, 1)
        ink = (r < 100) & (g < 130) & (b - r > 35)
        y, x = np.where(ink if changed is None else ink & changed)
        return (int(np.ptp(x) + 1), int(np.ptp(y) + 1)) if x.size else (0, 0)

    x, y = sign["qa"]["pos"]
    render_box = (x - 80, y, 160, math.ceil(sign["qa"]["size"] * 1.2))
    rendered = crop(render, render_box)
    changed = np.abs(rendered - crop(source, render_box)).max(axis=2) > 20
    return extent(crop(source, sign["qa"]["logo_word_box"])), extent(rendered, changed)


def compare(signs, rate, rendered_clip, frame_at, baseline=None, evidence=None, logo_sizes=None):
    def inspect(item):
        index, sign = item
        spec = sign["qa"]["ink_source"]
        start = spec.get("time", max(0, (math.ceil((sign["start"] + sign["end"]) / 2 * rate) - 0.5) / rate))
        with rendered_clip(start, start + 0.11) as clips:
            render, source = (frame_at(path, 0) for path in clips)
        logo = (start, *logo_word_dimensions(sign, render, source)) if sign["qa"].get("logo_word_size") else None
        box = list(spec["box"])
        if "entry_parent" in sign:
            _, dx, _ = min(sign["entry_offsets"], key=lambda item: abs(item[0] - sign["start"]))
            box[0] += dx
        src = sample_ink(crop(source, box), spec["parts"], spec["kind"], spec["background"], spec.get("regions"))
        actual_fill, actual_edge = render_ink(baseline[index] if baseline is not None else sign, render, source)
        label = f'{start:.3f} {sign["jp"]}'
        if src is None:
            return (math.inf, f'{label} source ink unmeasured'), logo
        expected_fill = [tuple(map(int, colour_rgb(c))) for c in src["fill"]]
        expected_edge = tuple(map(int, colour_rgb(src["outline"]))) if src["outline"] else None
        fill = max(distances(expected_fill, actual_fill))
        edge = distances([expected_edge], [actual_edge])[0]
        if evidence is not None:
            evidence(sign, box, render, source)
        return (max(fill, edge),
                f'{label} fill ΔE {fill:.2f} {expected_fill} → {actual_fill}; outline ΔE {edge:.2f} {expected_edge} → {actual_edge}'), logo

    rows = []
    with ThreadPoolExecutor(max_workers=1 if evidence else 2) as workers:
        for i, (row, logo) in enumerate(workers.map(inspect, enumerate(signs)), 1):
            rows.append(row)
            if logo is not None and logo_sizes is not None:
                logo_sizes.append(logo)
            if i % 50 == 0:
                print(f"      colour {i}/{len(signs)} frames compared", flush=True)
    return sorted(rows, key=lambda row: row[0], reverse=True)
