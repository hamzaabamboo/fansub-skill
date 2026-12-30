"""Cover rectangles [x, y, w, h] at rest: fixed rectangles measured on gridded source frames, or speech-bubble tags measured per instance.

A bubble's cover is the gap between its two dotted bands of `covers.bubble.band` colour: rows holding a run of at least 150 px of that
colour, bands at least 5 rows thick, two bands 60-170 px apart whose ends agree within 40 px; the gap is trimmed 14 px / 12 px at the
dark ends. `notch` finds the corner mark of `covers.bubble.corner` colour so the cover outline can leave it visible.
"""
import numpy as np
from scipy import ndimage


def bubble(cfg, row, frame):
    band = cfg.covers["bubble"]["band"]
    x, y, w, h = row["box"]
    top, left = max(0, y - 20), max(0, x - 40)
    area = frame[top:min(frame.shape[0], y + h + 40), left:min(frame.shape[1], x + w + 40)].astype(int)
    navy = np.abs(area - band).max(axis=2) < 45
    navy = ndimage.binary_closing(np.pad(navy, ((0, 0), (20, 20))), structure=np.ones((1, 17)))[:, 20:-20]
    bands = []
    for i, line in enumerate(navy):
        labels, count = ndimage.label(line)
        if not count:
            continue
        sizes = np.bincount(labels)[1:]
        run = np.flatnonzero(labels == sizes.argmax() + 1)
        if len(run) < 150:
            continue
        if bands and i - bands[-1][-1][0] <= 2:
            bands[-1].append((i, int(run.min()), int(run.max())))
        else:
            bands.append([(i, int(run.min()), int(run.max()))])
    ends = lambda b: (np.median([r[1] for r in b]), np.median([r[2] for r in b]))
    thick = [b for b in bands if len(b) >= 5]
    pairs = [(a, b) for a in thick for b in thick if 60 <= b[0][0] - a[-1][0] <= 170 and max(abs(np.subtract(ends(a), ends(b)))) < 40]
    if not pairs:
        raise ValueError(f"{row['id']} bubble bands not found: {[(len(b), b[0]) for b in bands]}")
    upper, lower = max(pairs, key=lambda p: ends(p[0])[1] - ends(p[0])[0])
    y0, y1 = top + upper[-1][0] + 1, top + lower[0][0]
    dark = np.abs(frame[(y0 + y1) // 2].astype(int) - band).max(axis=1) < 60
    start, end = left + int(ends(lower)[0]), left + int(ends(lower)[1])
    x0 = next(i for i in range(start, start - 80, -1) if dark[i]) + 14
    x1 = next(i for i in range(end - 6, end + 80) if dark[i]) - 12
    return x0, y0, x1 - x0, y1 - y0


def notch(cfg, rect, frame):
    x, y, w, h = rect
    corner = frame[y - 30:y + 60, x + w - 90:x + w + 60].astype(int)
    py, px = np.nonzero(np.abs(corner - cfg.covers["bubble"]["corner"]).max(axis=2) < 45)
    if len(px) < 200:
        return None
    return int(np.percentile(px, 0.5)) + x + w - 90 - 5, min(int(np.percentile(py, 99.5)) + y - 30 + 6, y + 28)


def cover(cfg, row, frame):
    key = row["id"]
    if key in cfg.flags:
        return cfg.flag_rect
    if key in cfg.centred:
        spec = cfg.centred[key]
        x, _, w, _ = row["box"]
        return round(x + w / 2) - spec["w"] // 2, spec["y"], spec["w"], spec["h"]
    if key in cfg.fixed:
        return cfg.fixed[key]
    if cfg.kind(row["kind_detail"])["cover"] == "bubble":
        return bubble(cfg, row, frame)
    raise KeyError(f"{key}: no cover rectangle (covers.fixed, plates, centred, flag) and its kind is not a bubble")
