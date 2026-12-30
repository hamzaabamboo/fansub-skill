"""Rendered ink of every fitted caption against its measured target, and collisions between captions. Library of gate.py."""
from statistics import median

from telop_layout import raster_offsets
from telop_optical import gaps
from telop_raster import Raster


def verify_layout(ep, signs):
    raster = Raster(ep.fonts, ep.cfg["styles"])
    bad, count = [], 0
    try:
        for sign in signs:
            qa = sign["qa"]
            if not qa.get("layout_required"):
                continue
            if "entry_parent" in sign and sign.get("motion_track"):
                continue
            count += 1
            layout = qa.get("layout")
            label = f'{sign["start"]:.3f} {sign["note"]}'
            if not layout:
                bad.append(f"{label}: needs a measured layout")
                continue
            x, y = qa["pos"]
            dx0, dy0, dx1, dy1 = raster_offsets(raster, sign["events"], qa["size"])
            actual = x + dx0, y + dy0, x + dx1, y + dy1
            left, top, right, bottom = layout["target"]
            if abs(actual[0] + actual[2] - left - right) > 1:
                bad.append(f"{label}: ink {actual}, target {layout['target']}")
            elif layout["mode"] == "box":
                if (abs(actual[1] + actual[3] - top - bottom) > 1 or actual[0] < left or
                        actual[1] < top or actual[2] > right or actual[3] > bottom):
                    bad.append(f"{label}: ink {actual} outside centered fit in {layout['target']}")
            elif "source_edge" in layout:
                separation = gaps(raster, sign["events"], layout["source_edge"])
                if not len(separation) or min(separation) != layout["gap"] or median(separation) != layout["median_gap"]:
                    bad.append(f"{label}: measured ink clearance differs from fitted clearance")
            elif max(top - actual[3], actual[1] - bottom) != layout["gap"]:
                bad.append(f"{label}: ink {actual}, source {layout['target']}, gap {layout['gap']}")
    finally:
        raster.close()
    return bad, count


def verify_collisions(ep, signs):
    raster = Raster(ep.fonts, ep.cfg["styles"])
    try:
        instances = [(s, raster.bounds(s["events"])) for s in signs]
    finally:
        raster.close()
    failures, tested = [], 0
    for i, (left, a) in enumerate(instances):
        if a is None:
            continue
        for right, b in instances[i + 1:]:
            if b is None or not (left["qa"].get("layout_required") or right["qa"].get("layout_required")):
                continue
            start = max(round(left["start"], 2), round(right["start"], 2))
            end = min(round(left["end"], 2), round(right["end"], 2))
            if start >= end:
                continue
            tested += 1
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                failures.append(f'{start:.2f}–{end:.2f} {left["note"]} {a} | {right["note"]} {b}')
    return failures, tested
