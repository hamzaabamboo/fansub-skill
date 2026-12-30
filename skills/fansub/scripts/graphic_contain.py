"""Every frame of every cover shape in a graphics ASS: each side of the cover outline must lie on the source panel -> <out>/contain.json.

A cover is a `\\p1` drawing event (opaque rectangle or notched outline) that hides source lettering under typeset English.
For every frame the event is live (within any `\\clip` and the screen) the outline is sampled 2 px inside the shape, grouped by
side. Each sample is panel background (within TOL of the cover colour), source lettering (within 75 of one of the kind's ink
colours) or foreign. A side fails above FOREIGN foreign samples (the cover ran onto something that is not panel) or above INK
lettering samples (a frame line or border under the cover). Frames with a fading alpha are counted separately and not judged,
because a translucent cover is compared against a moving source.
Event shape: Dialogue: <layer>,<start>,<end>,<style>,<id>,0,0,0,,{\\pos(0,0)\\1c&H00BBGGRR&...\\clip(x0,0,x1,1080)\\p1}m x y l ...
(the Name field is the graphic id, as graphics_gate.py requires; straight `m`/`l` segments are sampled, bezier control points count as vertices (an approximation)).
usage: uv run --no-project --with numpy --with scipy python3 graphic_contain.py <video> <graphics.ass> <inventory.tsv> <kinds.json> <out_dir> [--layer 10] [--style GfxShape] [id ...]
"""
import json
import re
import sys
from pathlib import Path

import numpy as np

from graphic_track import prepare
from graphic_video import Source, read_inventory

FOREIGN, INK, TOL = 0.12, 0.45, 30
SIDES = ("left", "right", "top", "bottom")


def stamp_frame(source, stamp):
    h, m, s = stamp.split(":")
    return source.at(int(h) * 3600 + int(m) * 60 + float(s))


def points(path):
    values = [int(v) for v in re.findall(r"-?\d+", path)]
    return list(zip(values[::2], values[1::2]))


def outline(poly):
    centre = np.mean(poly, axis=0)
    out = []
    for a, b in zip(poly, poly[1:] + poly[:1]):
        a, b = np.array(a, float), np.array(b, float)
        length = max(np.hypot(*(b - a)), 1)
        normal = np.array([a[1] - b[1], b[0] - a[0]]) / length
        if np.dot(normal, centre - (a + b) / 2) < 0:
            normal = -normal
        side = (0 if normal[0] > 0 else 1) if abs(normal[0]) > abs(normal[1]) else (2 if normal[1] > 0 else 3)
        out += [(*(a + (b - a) * t + normal * 2), side) for t in np.linspace(0.04, 0.96, int(length // 3) + 1)]
    return np.rint(out).astype(int)


def shape_events(source, ass, layer, style, wanted):
    pattern = re.compile(rf"Dialogue: {layer},([\d:.]+),([\d:.]+),{re.escape(style)},(\w+),0,0,0,,\{{(.*?)\}}(.*)")
    events = {}
    for line in Path(ass).read_text(encoding="utf-8").splitlines():
        m = pattern.match(line)
        if not m or (wanted and m[3] not in wanted):
            continue
        colour = re.search(r"\\1c&H00(\w\w)(\w\w)(\w\w)&", m[4])
        clip = re.search(r"\\clip\((\d+),\d+,(\d+),", m[4])
        for n in range(stamp_frame(source, m[1]), stamp_frame(source, m[2])):
            events.setdefault(m[3], {})[n] = ([int(colour[i], 16) for i in (3, 2, 1)], points(m[5]),
                                               (int(clip[1]), int(clip[2])) if clip else (0, source.width), "\\alpha" in m[4])
    return events


def main():
    args = sys.argv[1:]
    options = {"--layer": "10", "--style": "GfxShape"}
    for flag in options:
        if flag in args:
            i = args.index(flag)
            options[flag] = args[i + 1]
            del args[i:i + 2]
    if len(args) < 5:
        sys.exit(__doc__)
    video, ass, inventory, kinds_path, out = args[:5]
    wanted, out = set(args[5:]), Path(out)
    source = Source(video)
    kinds = json.loads(Path(kinds_path).read_text(encoding="utf-8"))
    inks = {r["id"]: prepare(r, kinds)["ink"] for r in read_inventory(inventory)}
    events = shape_events(source, ass, options["--layer"], options["--style"], wanted)
    report = {}
    for key, frames in events.items():
        first, last = min(frames), max(frames)
        ys = [y for _, poly, _, _ in frames.values() for _, y in poly]
        top, bottom = max(0, min(ys) - 4), min(source.height, max(ys) + 4)
        bad, faded, empty = {}, 0, 0
        for n, image in source.decode(first, last - first + 1, (0, top, source.width, bottom - top)):
            if n not in frames:
                continue
            colour, poly, clip, alpha = frames[n]
            if alpha:
                faded += 1
                continue
            p = outline(poly)
            p = p[(p[:, 0] >= max(0, clip[0] + 2)) & (p[:, 0] < min(source.width, clip[1] - 2)) & (p[:, 1] >= top) & (p[:, 1] < bottom)]
            if not len(p):
                empty += 1
                continue
            pixels = image[p[:, 1] - top, p[:, 0]].astype(int)
            ground = np.abs(pixels - colour).max(axis=1) < TOL
            ink = np.any([np.abs(pixels - c).max(axis=1) < 75 for c in inks[key]], axis=0) & ~ground
            for i, name in enumerate(SIDES):
                side = p[:, 2] == i
                if side.sum() < 5:
                    continue
                foreign, lettering = float((~ground & ~ink)[side].mean()), float(ink[side].mean())
                if foreign > FOREIGN or lettering > INK:
                    bad.setdefault(n, {})[name] = [round(foreign, 2), round(lettering, 2)]
        report[key] = {"frames": len(frames), "faded_unchecked": faded, "offscreen": empty, "bad": bad}
        if bad:
            ns = sorted(bad)
            print(key, len(frames), "bad", len(bad), f"{ns[0]}..{ns[-1]}", sorted({s for v in bad.values() for s in v}), bad[ns[len(ns) // 2]], flush=True)
    path = out / "contain.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() and wanted else {}
    path.write_text(json.dumps(old | report), encoding="utf-8")
    total = sum(r["frames"] - r["faded_unchecked"] for r in report.values())
    failed = sum(len(r["bad"]) for r in report.values())
    print(f"checked {total - failed}/{total} cover frames pass, {len(report)} covers, {sum(bool(r['bad']) for r in report.values())} with failures,"
          f" {sum(r['faded_unchecked'] for r in report.values())} faded frames not judged")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
