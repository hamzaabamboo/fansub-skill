"""Measured entrance motion of animated graphics -> motion.json, a superset of graphic_motion.py (same output schema).

Adds two measurements to graphic_motion.py's `shift`, `panel_edge` and `profile`, and `also`:
  card   two coloured boxes (a role strip and a name box) scale in horizontally over a card: per frame the horizontal extent of the two
         box colours inside the card rows; sx = extent / rest extent; dx recentres each box on its measured centre. Stops when the
         extent is not measurable or within 1.5 % of rest for the frame. Result is written for both ids.
  rise   a patch that rises into place: the rest patch matched at increasing dy (stops below 0.6); settled = first frame within 3 px.
Spec (JSON {id: {...}}), keyed by the id whose `hold_first` and `ref` (tracks_raw.json) anchor the measurement:
  "B1": {"method": "card", "partner": "B0", "rects": [[x,y,w,h] of the partner strip, [x,y,w,h] of this box]}
  "P1": {"method": "rise", "patch": [top, left, bottom, right]}
  "S1": {"method": "panel_edge", "rect": [x,y,w,h], "also": ["S0"]}      (any method; `also` copies the result to those ids)
  "T1": {"method": "shift", "dx": [-12, 12, 3], "dy": [-300, 80, 2]}  |  {"method": "profile", "colour": [r,g,b], "tol": 62, "background": f, "first": f}
usage: uv run --no-project --with numpy --with scipy python3 sehasu_graphics/entrances.py <video> <out_dir> <spec.json>
"""
import json
import sys
from pathlib import Path

import numpy as np

import _bootstrap
from graphic_motion import METHODS, REACH, modal, window


def card(source, track, out, spec, tracks):
    frames, ref = window(source, track)
    partner = tracks[spec["partner"]]
    rects = spec["rects"]
    colours = [modal(ref, r) for r in rects]
    top, bottom = rects[0][1] + 4, rects[1][1] + rects[1][3] - 4
    left, right = rects[1][0] - 130, rects[1][0] + rects[1][2] + 40

    def extent(image):
        part = image[top:bottom, left:right].astype(int)
        mask = np.any([np.abs(part - c).max(axis=2) < 24 for c in colours], axis=0)
        columns = np.flatnonzero(mask.mean(axis=0) > 0.4)
        return None if len(columns) < 6 else (left + int(columns.min()), left + int(columns.max()))

    rest = extent(ref)
    if rest is None:
        raise ValueError(f"{track['id']}: card box colours not found at rest in rects {rects}")
    l0, r0 = rest
    motion = {spec["partner"]: {}, track["id"]: {}}
    for n in range(track["hold_first"] + 1, track["hold_first"] - 12, -1):
        found = extent(frames[n] if n in frames else source.frame(n))
        if found is None:
            break
        sx = (found[1] - found[0]) / (r0 - l0)
        if abs(sx - 1) < 0.015:
            continue
        for key, row in ((spec["partner"], partner), (track["id"], track)):
            bx, _, bw, _ = row["box"]
            centre = bx + (bw - 1) / 2
            dx = (sum(found) / 2) + (centre - (l0 + r0) / 2) * sx - centre
            motion[key][n] = [1, round(dx), 0, round(sx, 3), 1.0, 1]
    return {key: (m, max(m, default=track["hold_first"] - 1) + 1) for key, m in motion.items()}


def rise(source, track, out, spec, tracks):
    frames, ref = window(source, track)
    top, left, bottom, right = spec["patch"]
    patch = ref[top:bottom, left:right].astype(np.int16)

    def score(image, dy):
        rows = min(bottom - top, image.shape[0] - top - dy)
        if rows < 3:
            return 0.0
        return float((np.abs(image[top + dy:top + dy + rows, left:right].astype(np.int16) - patch[:rows]).max(axis=2) < 45).mean())

    motion = {}
    for n in range(track["ref"], max(-1, track["hold_first"] - REACH), -1):
        image = frames[n] if n in frames else source.frame(n)
        previous = motion[n + 1][2] if n + 1 in motion else 0
        dy = max(range(previous, image.shape[0] - top - 2), key=lambda d: score(image, d))
        value = score(image, dy)
        if value < 0.6:
            break
        motion[n] = [round(value, 3), 0, dy, 1.0, 1.0, 1]
    settled = track["ref"]
    while settled - 1 in motion and motion[settled - 1][2] <= 3:
        settled -= 1
    return {n: v for n, v in motion.items() if n < settled}, settled


def measure(key, item, source, out, tracks):
    track = tracks[key]
    if item["method"] == "card":
        return card(source, track, out, item, tracks)
    if item["method"] == "rise":
        motion, settled = rise(source, track, out, item, tracks)
    else:
        motion, settled = METHODS[item["method"]](source, track, out, item)
    return {key: (motion, settled)}


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    from graphic_video import Source
    source, out = Source(sys.argv[1]), Path(sys.argv[2])
    spec = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    tracks = json.loads((out / "tracks_raw.json").read_text(encoding="utf-8"))
    result = {}
    for key, item in spec.items():
        for target, (motion, settled) in measure(key, item, source, out, tracks).items():
            for name in [target, *item.get("also", [])]:
                result[name] = {"motion": {str(n): v for n, v in motion.items()}, "hold_first": settled}
            frames = sorted(motion)
            print(target, item["method"], f"{len(frames)} frames", (frames[0], frames[-1]) if frames else "no motion", flush=True)
    (out / "motion.json").write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
