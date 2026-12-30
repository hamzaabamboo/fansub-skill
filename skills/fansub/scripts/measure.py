"""Measure rendered subtitle/typesetting boxes at given times (ASS vs clean source frame).

Prints every changed row-run with its y range, x range and centre, so positions and centring are
measured, not eyeballed. Also: `measure.py <episode_dir> --source <t>` prints dark/border rows of a
clean source frame column (find card edges and band lines before choosing positions).
usage: measure.py <episode_dir> <t> [<t> ...] | --source <t> [x]
"""
import sys

import numpy as np

from fansub_lib import episode_from_argv, mpv_frame, rgb

ep = episode_from_argv()
ep.frames.mkdir(parents=True, exist_ok=True)


def runs(mask):
    r = np.nonzero(mask.any(axis=1))[0]
    if not len(r):
        return []
    out, s = [], r[0]
    for a, b in zip(r, r[1:]):
        if b - a > 3:
            out.append((s, a))
            s = b
    out.append((s, r[-1]))
    return out


args = sys.argv[2:]
if args and args[0] == "--source":
    t, x = args[1], int(args[2]) if len(args) > 2 else 960
    g = rgb(mpv_frame(ep, t, ep.frames / f"src_{t}.png", subs=False)).astype(int).mean(axis=2)
    col = g[:, x - 3:x + 3].mean(axis=1)
    print("rows darker than 205 at x", x, [(y, int(v)) for y, v in enumerate(col) if v < 205])
    sys.exit()
for t in args:
    on = rgb(mpv_frame(ep, t, ep.frames / f"m_{t}_1.png")).astype(int)
    off = rgb(mpv_frame(ep, t, ep.frames / f"m_{t}_0.png", subs=False)).astype(int)
    d = np.abs(on - off).max(axis=2) > 30
    for a, b in runs(d):
        cols = np.nonzero(d[a:b + 1].any(axis=0))[0]
        print(f"{t} y {a}-{b} x {cols.min()}-{cols.max()} centre {(cols.min() + cols.max()) / 2:.1f}")
