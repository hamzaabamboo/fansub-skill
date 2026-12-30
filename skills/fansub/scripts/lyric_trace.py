"""Trace still, burned-in lettering into ASS drawings, one per character column group -> JSON on stdout.

The lettering is static white with a dark edge while the footage moves, so the per-pixel minimum over the line's
frames keeps only the lettering. The mask is upsampled, thresholded and its contours become `\\p4` paths.
Output: {"box": [x0, y0, x1, y1], "glyphs": [{"x0", "x1", "path"}]}, or null when nothing was found. `path` is relative
to (0, 0) of the frame, so events use \\an7\\pos(0,0)\\p4. As a library: trace(video, start, end, box, chars).
usage: uv run --no-project --with numpy --with opencv-python-headless python3 lyric_trace.py <video> <start> <end> <x0,y0,x1,y1> <chars>
"""
import json
import subprocess
import sys

import cv2
import numpy as np

SCALE = 4
PEN = 8


def still(video, start, end, box, frames=10):
    x0, y0, x1, y1 = box
    w, h = (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2
    step = max(1, int((end - start) * 30 / frames))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(video),
                          "-vf", f"select=not(mod(n\\,{step})),crop={w}:{h}:{x0}:{y0}", "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).min(axis=3).min(axis=0)


def groups(mask, count):
    cols = np.nonzero(mask.any(axis=0))[0]
    runs = np.split(cols, np.nonzero(np.diff(cols) > 1)[0] + 1)
    runs = [[int(r[0]), int(r[-1]) + 1] for r in runs]
    while len(runs) > count:
        i = min(range(len(runs) - 1), key=lambda k: (runs[k + 1][1] - runs[k][0]) + 2 * (runs[k + 1][0] - runs[k][1]))
        runs[i:i + 2] = [[runs[i][0], runs[i + 1][1]]]
    return runs


def trace(video, start, end, box, count):
    return vectorise(still(video, start, end, box), box[0], box[1], count)


def vectorise(grey, x0, y0, count):
    """Lettering-only grey still (origin x0, y0) -> glyph paths."""
    top = np.percentile(grey[grey > 120], 95) if (grey > 120).any() else 255
    big = cv2.resize(grey, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_CUBIC)
    mask = (big > top * 0.62).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] < 14 * SCALE * SCALE:
            mask[lab == i] = 0
    if not mask.any():
        return None
    runs = groups(mask, count)
    contours, _ = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    paths = [[] for _ in runs]
    for c in contours:
        c = cv2.approxPolyDP(c, 0.28 * SCALE, True).reshape(-1, 2)
        if len(c) < 3:
            continue
        k = next(i for i, (a, b) in enumerate(runs) if a - 1 <= c[:, 0].min() and c[:, 0].max() <= b + 1)
        p = np.round((c / SCALE + [x0, y0]) * PEN).astype(int)
        paths[k].append(f"m {p[0][0]} {p[0][1]} l " + " ".join(f"{a} {b}" for a, b in p[1:]))
    ys = np.nonzero(mask.any(axis=1))[0]
    return {"box": [x0 + runs[0][0] / SCALE, y0 + ys[0] / SCALE, x0 + runs[-1][1] / SCALE, y0 + ys[-1] / SCALE],
            "glyphs": [{"x0": x0 + a / SCALE, "x1": x0 + b / SCALE, "path": " ".join(p)} for (a, b), p in zip(runs, paths)]}


if __name__ == "__main__":
    video, start, end, box, chars = sys.argv[1:]
    print(json.dumps(trace(video, float(start), float(end), [int(v) for v in box.split(",")], int(chars))))
