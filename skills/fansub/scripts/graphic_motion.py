"""Measured entrance motion of animated graphics, refined beyond graphic_track.py -> <out>/motion.json.

Each id in the spec is measured backwards from its hold (`hold_first` of tracks_raw.json) until the match fails; the
result is {frame: [match, dx, dy, sx, sy, 1]} plus the first frame at which the graphic has settled:
  shift       translation of the stored ink template: best (dx, dy) in the given ranges per frame, refined +-1 px; stops at
              match < 0.5. For titles that glide in over a fixed backdrop.
  panel_edge  a boxed panel whose body slides in from the side: the left edge of the longest run (>= 500 px, or touching
              the frame edge) of top/bottom padding rows equal to the panel's own modal colour (runs shorter than 60 px
              bridged); dx is the distance to the resting edge; settled = first frame within 3 px of rest.
  profile     a wipe/teaser whose lettering is too soft to template-match: the column histogram (smoothed by `smooth` px)
              of pixels near `colour` that also differ from a background frame is correlated against the resting profile
              shifted left by 0..1800 px, with a small penalty against jumping backwards.
Spec: {"G1": {"method": "shift", "dx": [-12, 12, 3], "dy": [-300, 80, 2]},
       "G2": {"method": "panel_edge", "rect": [x, y, w, h]},
       "G3": {"method": "profile", "colour": [r, g, b], "tol": 62, "background": frame, "first": frame, "smooth": 60}}
Motion boundaries measured here supersede the tracker's coarse search; the result still needs a rendered
source-versus-render check on every motion frame (gate_motion.py, graphic_contain.py).
usage: uv run --no-project --with numpy --with scipy python3 graphic_motion.py <video> <out_dir> <spec.json>
"""
import json
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

from graphic_video import Source

REACH = 48


def runs(flags):
    edges = np.flatnonzero(np.diff(np.concatenate([[0], flags.astype(np.int8), [0]])))
    return list(zip(edges[::2], edges[1::2]))


def modal(frame, rect):
    x, y, w, h = rect
    pixels = frame[y:y + h, x:x + w].reshape(-1, 3)
    keys, counts = np.unique(pixels // 12, axis=0, return_counts=True)
    return np.median(pixels[(pixels // 12 == keys[counts.argmax()]).all(axis=1)], axis=0)


def window(source, track):
    lo = max(0, track["hold_first"] - REACH)
    return dict(source.decode(lo, track["hold_first"] - lo + 1)), source.frame(track["ref"])


def walk(track, measure):
    out, previous = {}, 0
    for n in range(track["hold_first"] - 1, max(-1, track["hold_first"] - REACH), -1):
        found = measure(n, previous)
        if found is None:
            break
        previous, out[n] = found
    return out


def shift(source, track, out, spec):
    frames, ref = window(source, track)
    y, x = np.load(out / "tracks" / f"{track['id']}.npz")["ink"]
    step = max(1, len(y) // 700)
    y, x = y[::step], x[::step]
    colours = ref[y, x].astype(np.int16)
    dxs, dys = (range(a, b + 1, s) for a, b, s in (spec["dx"], spec["dy"]))

    def score(image, dx, dy):
        qy, qx = y + dy, x + dx
        ok = (qy >= 0) & (qy < image.shape[0]) & (qx >= 0) & (qx < image.shape[1])
        if ok.mean() < 0.4:
            return 0.0
        return float((np.abs(image[qy[ok], qx[ok]].astype(np.int16) - colours[ok]).max(axis=1) < 60).mean())

    def measure(n, previous):
        best = max(((dx, dy) for dx in dxs for dy in dys), key=lambda p: score(frames[n], *p))
        best = max(((best[0] + i, best[1] + j) for i in (-1, 0, 1) for j in (-1, 0, 1)), key=lambda p: score(frames[n], *p))
        value = score(frames[n], *best)
        return (0, [round(value, 3), best[0], best[1], 1.0, 1.0, 1]) if value >= 0.5 else None

    return walk(track, measure), track["hold_first"]


def panel_edge(source, track, out, spec):
    frames, ref = window(source, track)
    x, y, w, h = spec["rect"]
    colour = modal(ref, spec["rect"])

    def edge(image):
        padding = np.concatenate([image[y:y + 6], image[y + h - 6:y + h]]).astype(int)
        flags = (np.abs(padding - colour).max(axis=2) < 16).mean(axis=0) > 0.6
        for a, b in runs(~flags):
            if b - a <= 60 and a > 0 and b < flags.size:
                flags[a:b] = True
        longest = max(runs(flags), key=lambda r: r[1] - r[0], default=(0, 0))
        if longest[1] - longest[0] >= 500 or (longest[1] >= flags.size - 15 and longest[1] - longest[0] >= 8):
            return int(longest[0])
        return None

    rest = edge(ref)
    if rest is None:
        raise ValueError(f"{track['id']}: panel edge not found at rest")
    distance = {}
    for n in range(track["ref"], max(-1, track["hold_first"] - REACH), -1):
        found = edge(frames[n] if n in frames else source.frame(n))
        if found is None or (distance and found - rest < distance[n + 1] - 3):
            break
        distance[n] = max(0, found - rest)
    settled = track["ref"]
    while settled - 1 in distance and distance[settled - 1] <= 3:
        settled -= 1
    return {n: [1, d, 0, 1.0, 1.0, 1] for n, d in distance.items() if n < settled}, settled


def profile(source, track, out, spec):
    frames, ref = window(source, track)
    bx, by, bw, bh = track["box"]
    background = source.frame(spec["background"]).astype(int)
    colour, tol = np.array(spec["colour"]), spec.get("tol", 62)

    def columns(image):
        part = image[by + 8:by + bh - 8].astype(int)
        mask = (np.abs(part - colour).max(axis=2) < tol) & (np.abs(part - background[by + 8:by + bh - 8]).max(axis=2) > 28)
        return ndimage.uniform_filter1d(mask.sum(axis=0).astype(float), spec.get("smooth", 60))

    rest = columns(ref)
    rest[:bx] = 0
    rest[bx + bw:] = 0

    def match(seen, s):
        moved = np.zeros_like(rest)
        moved[:rest.size + s] = rest[-s:] if s else rest
        norm = np.linalg.norm(seen) * np.linalg.norm(moved)
        return float(seen @ moved / norm) if norm else 0.0

    motion = {}
    for n in range(track["hold_first"] - 1, spec["first"] - 1, -1):
        seen = columns(frames[n] if n in frames else source.frame(n))
        previous = motion[n + 1][1] if n + 1 in motion else 0
        best = max(range(previous, -1800, -3), key=lambda s: match(seen, s) - (previous - s) * 2e-5)
        motion[n] = [round(match(seen, best), 3), best, 0, 1.0, 1.0, 1]
    return motion, track["hold_first"]


METHODS = {"shift": shift, "panel_edge": panel_edge, "profile": profile}


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    source, out = Source(sys.argv[1]), Path(sys.argv[2])
    spec = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    tracks = json.loads((out / "tracks_raw.json").read_text(encoding="utf-8"))
    result = {}
    for key, item in spec.items():
        motion, settled = METHODS[item["method"]](source, tracks[key], out, item)
        result[key] = {"motion": motion, "hold_first": settled}
        frames = sorted(motion)
        print(key, item["method"], f"{len(frames)} frames", (frames[0], frames[-1], motion[frames[0]][1:4], motion[frames[-1]][1:4]) if frames else "no motion", flush=True)
    (out / "motion.json").write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
