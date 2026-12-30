"""Measure the solid ink in source glyphs independently of layout."""
import hashlib
from pathlib import Path

import numpy as np

from fansub_lib import ass_colour, colour_rgb
from telop_measure import ring

REVISION = "db67efefce"
GOLD_REVISION = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:10]


def close(img, rgb, tolerance):
    return np.abs(img - rgb).max(axis=2) <= tolerance


def modes(pixels, limit):
    if not len(pixels):
        return []
    indices = pixels // 8 @ np.array([1024, 32, 1])
    counts = np.bincount(indices, minlength=32768)
    ranked = np.argsort(counts)[-limit:][::-1]
    colours = []
    for i in ranked[counts[ranked] > 0]:
        rgb = np.rint(np.median(pixels[indices == i], axis=0)).astype(int)
        if all(np.max(np.abs(rgb - previous)) > 16 for previous in colours):
            colours.append(rgb)
    return colours


def mode(pixels):
    candidates = modes(pixels, 1)
    if candidates:
        rgb = candidates[0]
        return np.rint(np.median(pixels[np.abs(pixels - rgb).max(axis=1) <= 7], axis=0)).astype(int)
    return None


def solid(mask):
    return mask & ~ring(~mask, (1,))


def boxed_fill(img, bg):
    paper = close(img, colour_rgb(bg), 34)
    foreground = ~paper
    inset = max(2, min(5, img.shape[0] // 8))
    foreground[:inset] = foreground[-inset:] = False
    foreground[:, :inset] = foreground[:, -inset:] = False
    foreground[paper.mean(axis=1) < 0.05] = False
    foreground[:, paper.mean(axis=0) < 0.05] = False
    supported = foreground & ring(paper, range(1, 7))
    rgb = mode(img[supported])
    return {"fill": [ass_colour(rgb)], "outline": None, "rim": None, "shadow": None} if rgb is not None else None


def near_ink(mask, excluded, distance):
    return ring(mask, range(1, distance + 1)) & ~mask & ~excluded


def outlined_fill(img, parts, kind):
    if not img.size:
        return None
    ceiling = {"card": 75, "talk": 22}.get(kind, 50)
    dark = img.max(axis=2) <= ceiling
    white = img.min(axis=2) >= 224
    on_edge = ring(dark, (2, 3, 4, 5)) | ring(white, (2, 3, 4, 5))
    candidates = modes(img[on_edge], 36) if on_edge.any() else []
    if kind == "talk":
        between = dark & ring(white, (1, 2, 3, 4))
        surround = ring(between, range(1, 9))
        interior = [c for c in candidates if c.max() > ceiling + 12 and c.min() < 224]
        if interior:
            candidates = interior
        if not candidates:
            candidates = modes(img.reshape(-1, 3), 24)
    elif kind == "card":
        surround = ring(dark, (1, 2, 3, 4, 5)) & ~dark
        candidates = modes(img[surround], 24)
    else:
        surround = on_edge
        candidates = modes(img.reshape(-1, 3), 32)
    ranked = []
    for c in candidates:
        mask = close(img, c, 16)
        area = mask.sum()
        if area < 8:
            continue
        core = solid(mask)
        boundary = ring(mask, (2, 3, 4)) & ~mask
        difference = np.abs(img - c).max(axis=2)
        contrasted = (boundary & (difference > 70)).sum()
        support = (mask & surround).sum()
        score = ((contrasted + 2 * support) * max(1, core.sum()) / area) / area ** 0.35
        if kind == "talk":
            ink = (core & surround).sum()
            score = ink ** 2 / max(1, core.sum())
        ranked.append((score, c, mask))
    if len(ranked) < parts:
        return None
    picked = sorted(ranked, key=lambda row: row[0], reverse=True)[:parts]
    if kind == "card" and parts > 1:
        colours = [c for c in candidates if c.max() - c.min() >= 35]
        if len(colours) >= parts:
            picked = []
            for colour in colours[:parts]:
                core = solid(close(img, colour, 24))
                centre = mode(img[core])
                picked.append((0, centre if centre is not None else colour, core))
    if parts > 1:
        picked.sort(key=lambda row: np.nonzero(row[2])[1].mean())
    fills = [c for _, c, _ in picked]
    fill = fills[0]
    mask = np.logical_or.reduce([m for _, _, m in picked])
    primary = near_ink(mask, np.zeros_like(mask), 6)
    dark_edge, white_edge = primary & dark, primary & white
    edge = None
    if dark_edge.sum() >= max(10, mask.sum() * 0.08) and fill.max() > ceiling + 12:
        edge = mode(img[dark_edge])
    elif white_edge.sum() >= max(10, mask.sum() * 0.08) and fill.min() < 200:
        edge = mode(img[white_edge])
    rim, shadow = None, None
    if edge is not None and edge.max() <= ceiling and fill.max() > ceiling + 12:
        edge_mask = dark_edge & ring(mask, (1, 2, 3, 4, 5))
        outside = near_ink(edge_mask, mask, 6) & white
        if outside.sum() >= max(15, edge_mask.sum() * 0.30):
            rim = mode(img[outside])
            far = near_ink(outside, mask | edge_mask, 6) & dark
            above = far & ring(np.roll(outside, -3, axis=0), (1, 2))
            below = far & ring(np.roll(outside, 3, axis=0), (1, 2))
            if below.sum() > max(15, above.sum() * 1.4):
                shadow = mode(img[below])
    width = 0
    if edge is not None:
        near = close(img, edge, 16) & primary
        widths = [(near & ring(mask, range(1, d + 1))).sum() for d in range(1, 7)]
        width = next((d for d, n in enumerate(widths, 1) if n >= widths[-1] * 0.8), 6)
    return {"fill": [ass_colour(c) for c in fills], "width": width,
            "outline": ass_colour(edge) if edge is not None else None,
            "rim": ass_colour(rim) if rim is not None else None,
            "shadow": ass_colour(shadow) if shadow is not None else None}



def gold_ink(img, parts):
    r, g, b = img.transpose(2, 0, 1)
    mask = (r > 182) & (g > 130) & (b < 135) & (g - b > 80)
    ys, _ = np.where(mask)
    if not ys.size:
        return None
    bounds = np.rint(np.linspace(ys.min(), ys.max() + 1, parts + 1)).astype(int)
    fills = [mode(img[a:b][mask[a:b]]) for a, b in zip(bounds, bounds[1:])]
    edge = ring(mask, (1, 2, 3, 4, 5, 6)) & ~mask
    outer = ring(mask, (6, 7, 8, 9, 10, 11, 12)) & ~mask
    outline = mode(img[edge & (r < 125) & (g < 99) & (r > g) & (b < 70)])
    rim = mode(img[outer & (img.min(axis=2) > 215)])
    if outline is None or rim is None or any(c is None for c in fills):
        return None
    return {"width": 6, "glow": 8, "outline": ass_colour(outline), "rim": ass_colour(rim),
            "fill": [ass_colour(c) for c in fills], "shadow": None}


def sample_ink(img, parts, kind, bg, regions=None):
    if regions and regions.get("gold"):
        return gold_ink(img, parts)
    if kind == "logo" and regions and regions.get("navy_logo"):
        r, g, b = img.transpose(2, 0, 1)
        navy = (r < 100) & (g < 130) & (b - r > 35)
        halo = ring(navy, (2, 3, 4)) & ~navy & (r > 195) & (g > 160) & (b > 170)
        fill, outline = mode(img[solid(navy)]), mode(img[halo])
        if fill is None or outline is None:
            return None
        return {"width": regions["width"], "rim": None, "shadow": None, "outline": ass_colour(outline), "fill": [ass_colour(fill)]}
    if regions:
        ink = {"width": regions.get("width", 0), "rim": None, "shadow": None, "outline": None}
        for layer, boxes in regions.items():
            if layer == "width":
                continue
            colours = [ass_colour(mode(img[y:y + h, x:x + w].reshape(-1, 3))) for x, y, w, h in boxes]
            ink[layer] = colours if layer == "fill" else colours[0]
        return ink
    return boxed_fill(img, bg) if bg else outlined_fill(img, parts, kind)


def measure_ink(measure, t, box, parts, kind, bg, regions):
    def sample(t, box, parts, kind, bg, regions):
        img, ox, oy = measure.crop(t, *box, 0)
        return sample_ink(img[oy:oy + box[3], ox:ox + box[2]], parts, kind, bg, regions)

    revision = GOLD_REVISION if regions and regions.get("gold") else REVISION
    return measure.cached(f"ink-{revision}", sample, t, box, parts, kind, bg, regions)
