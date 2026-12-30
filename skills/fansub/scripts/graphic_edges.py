"""Beyond each hold: per-frame fade alpha, partial progressive lettering before the onset, wipe reveal windows -> <out>/edges.json.

For every id in tracks_raw.json (graphic_track.py):
  fade     frames after hold_last / before hold_first whose ink still correlates with the reference: alpha is the
           regression slope of the frame's luminance on the reference's (mean-removed) over ink + ring pixels, corr the
           correlation. Walking outward stops at alpha < FLOOR_ALPHA, corr < FLOOR_CORR or when alpha rises again.
  alpha    the accepted ramp: at least three frames, the first two reaching 0.6 and some frame at or below 0.5, else the
           candidate is only static compression residue and is dropped. Typeset covers scale their opacity with it.
  partial  (--partial kinds) frames before the onset where only the head or tail 22 % of the lettering already matches:
           a caption that types or wipes on shows its first letters before the full-lettering match starts
  reveal   (--wipe id:ground=r,g,b:bar=r,g,b:probe=x0,x1:centre=cx) a bar wiped open from its centre over a
           ground colour: per frame the [x0, x1] run of the bar colour containing `centre`, on a 2-px row `box.y - 6`
usage: uv run --no-project --with numpy --with scipy python3 graphic_edges.py <video> <out_dir> [--partial kind,kind] [--wipe spec ...]
"""
import json
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

from graphic_video import Source

LEAD, TAIL, FLOOR_ALPHA, FLOOR_CORR = 45, 24, 0.12, 0.45


def near(pixels, colour, tol=40):
    return np.abs(pixels.astype(int) - colour).max(axis=-1) < tol


def points(out, key, size):
    y, x = np.load(out / "tracks" / f"{key}.npz")["ink"]
    top, left = max(0, y.min() - 5), max(0, x.min() - 5)
    crop = (int(left), int(top), int(min(size[0], x.max() + 6) - left), int(min(size[1], y.max() + 6) - top))
    ink = np.zeros((crop[3], crop[2]), bool)
    ink[y - top, x - left] = True
    ring = ndimage.binary_dilation(ink, iterations=3) & ~ndimage.binary_dilation(ink, iterations=1)
    return crop, ink, ring


def fades(track, frames, ref, mask):
    a = ref[mask].astype(float).mean(axis=1)
    a -= a.mean()
    out = {}
    for step, edge in ((-1, track["hold_first"]), (1, track["hold_last"])):
        n, last = edge + step, 1.0
        while n in frames:
            b = frames[n][mask].astype(float).mean(axis=1)
            b -= b.mean()
            alpha = float((a * b).sum() / (a * a).sum())
            corr = float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum() + 1e-9))
            if alpha < FLOOR_ALPHA or corr < FLOOR_CORR or alpha > last + 0.05:
                break
            out[n] = [round(min(1.0, alpha), 3), round(corr, 3)]
            last, n = min(1.0, alpha), n + step
    return out


def ramp(track, fade):
    alpha = {}
    for side in (-1, 1):
        part = {n: v for n, v in fade.items() if (n - track["hold_first"]) * side > 0 and (side < 0 or n > track["hold_last"])}
        ordered = dict(sorted(part.items(), key=lambda kv: side * kv[0]))
        values = [v[0] for v in ordered.values()]
        if len(values) >= 3 and max(values[:2]) >= 0.6 and min(values) <= 0.5:
            alpha.update({n: v[0] for n, v in ordered.items()})
    return alpha


def partials(track, frames, ref, ink):
    y, x = np.nonzero(ink)
    span = x.max() - x.min()
    out = {}
    for name, part in (("head", x < x.min() + span * 0.22), ("tail", x > x.max() - span * 0.22)):
        want = ref[y[part], x[part]].astype(int)
        out[name] = [n for n in sorted(frames) if n < track["hold_first"]
                     and (np.abs(frames[n][y[part], x[part]].astype(int) - want).max(axis=1) < 42).mean() > 0.8]
    return out


def wipe(source, track, spec):
    x, y, w, h = track["box"]
    row, lo = y - 6, max(0, track["hold_first"] - 36)
    x0, x1 = spec["probe"]
    out, seen_ground = {}, False
    for n, frame in source.decode(lo, track["hold_first"] - lo + 24, (0, row, source.width, 2)):
        line = frame[0]
        ground = near(line[x0:x1], spec["ground"]).mean() > 0.5
        bar = near(line[x0:x1], spec["bar"]).mean() > 0.5
        seen_ground |= ground
        if not (seen_ground and bar):
            continue
        solid = ndimage.binary_closing(near(line, spec["bar"]), iterations=3)
        labels, _ = ndimage.label(solid)
        run = np.flatnonzero(labels == labels[spec["centre"]])
        out[n] = [int(run.min()), int(run.max()) + 1]
    return out


def parse_wipe(text):
    key, *parts = text.split(":")
    spec = {}
    for part in parts:
        name, value = part.split("=")
        values = [int(v) for v in value.split(",")]
        spec[name] = values[0] if name == "centre" else values if name == "probe" else tuple(values)
    return key, spec


def main():
    args = sys.argv[1:]
    kinds, wipes = set(), {}
    for flag in ("--partial", "--wipe"):
        while flag in args:
            i = args.index(flag)
            if flag == "--partial":
                kinds = set(args[i + 1].split(","))
            else:
                key, spec = parse_wipe(args[i + 1])
                wipes[key] = spec
            del args[i:i + 2]
    if len(args) != 2:
        sys.exit(__doc__)
    source, out = Source(args[0]), Path(args[1])
    tracks = json.loads((out / "tracks_raw.json").read_text(encoding="utf-8"))
    result = {}
    live = [t for t in tracks.values() if "error" not in t]
    for i, track in enumerate(live, 1):
        crop, ink, ring = points(out, track["id"], (source.width, source.height))
        ref = source.frame(track["ref"], crop)
        lo = max(0, track["hold_first"] - LEAD)
        frames = dict(source.decode(lo, track["hold_first"] - lo, crop))
        frames.update(source.decode(track["hold_last"] + 1, TAIL, crop))
        entry = {"fade": fades(track, frames, ref, ink | ring)}
        entry["alpha"] = ramp(track, entry["fade"])
        if track["kind"] in kinds:
            entry["partial"] = partials(track, frames, ref, ink)
        if track["id"] in wipes:
            entry["reveal"] = wipe(source, track, wipes[track["id"]])
        result[track["id"]] = entry
        if i % 30 == 0:
            print(i, len(live), flush=True)
    (out / "edges.json").write_text(json.dumps(result), encoding="utf-8")
    for key, entry in result.items():
        found = {k: v for k, v in entry.get("partial", {}).items() if len(v) >= 4}
        if found:
            print("partial", key, {k: [v[0], v[-1], len(v)] for k, v in found.items()}, tracks[key]["hold_first"])
        if entry.get("reveal"):
            r = sorted(entry["reveal"].items())
            print("reveal", key, r[:1] + r[-1:], tracks[key]["hold_first"])
    print("faded", sum(bool(e["alpha"]) for e in result.values()), "of", len(result))


if __name__ == "__main__":
    main()
