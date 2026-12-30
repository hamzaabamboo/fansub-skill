"""Source-vs-render check for every boxed sign (plates, cards, tables): one sheet + numbers.

For every sign in build/telop_signs.json whose note matches the given pattern, at the middle of its
span: crops source and rendered frames around the cover box (source above, render below) into
build/frames/box_qa.jpg, and prints per instance:
  text_ratio  = English text height in the render / Japanese text height in the source, both
                measured as rows inside the box whose pixels differ from the box colour (target >= 0.9)
  box_dx/dy   = cover box edges minus the source box edges (px; source box = rows/cols where >= 50%
                of pixels match the cover colour)
  ring_kept   = share of the 4-px ring around the cover box unchanged between source and render
                (border, dashed lines; target 1.0)
usage: run.sh box_qa.py <episode_dir> <note regex>
"""
import json
import re
import subprocess
import sys

import numpy as np

from fansub_lib import colour_rgb, episode_from_argv, mpv_frame, rgb

ep = episode_from_argv()
pat = re.compile(sys.argv[2])
signs = [s for s in ep.read("telop_signs.json") if pat.search(s["note"])]
ep.frames.mkdir(parents=True, exist_ok=True)
tiles, rows = [], []


def text_rows(img, colour):
    diff = np.abs(img.astype(int) - colour).max(axis=2) > 60
    r = np.nonzero(diff.sum(axis=1) > max(2, 0.03 * img.shape[1]))[0]
    return (r.max() - r.min() + 1) if len(r) else 0


for i, s in enumerate(signs):
    shape = next(e for e in s["events"] if "shape" in e)
    m = re.search(r"pos\((-?\d+),(-?\d+)\).*?\\1c(&H[0-9A-F]+&)", shape["tags"])
    x, y, col = int(m.group(1)), int(m.group(2)), colour_rgb(m.group(3))
    w, h = shape["shape"][0], shape["shape"][1]
    t = round((s["start"] + s["end"]) / 2, 2)
    src = rgb(mpv_frame(ep, t, ep.frames / f"bq_src_{i}.png", subs=False)).astype(int)
    out = rgb(mpv_frame(ep, t, ep.frames / f"bq_out_{i}.png")).astype(int)
    match = np.abs(src[max(0, y - 20):y + h + 20, max(0, x - 20):x + w + 20] - col).max(axis=2) < 24
    rr, cc = np.nonzero(match.mean(axis=1) > 0.5)[0], np.nonzero(match.mean(axis=0) > 0.5)[0]
    sy0, sy1 = (max(0, y - 20) + rr.min(), max(0, y - 20) + rr.max()) if len(rr) else (y, y + h)
    sx0, sx1 = (max(0, x - 20) + cc.min(), max(0, x - 20) + cc.max()) if len(cc) else (x, x + w)
    jp_h = text_rows(src[sy0:sy1 + 1, sx0:sx1 + 1], col)
    en_h = text_rows(out[y:y + h, x:x + w], col)
    d = np.abs(out[y:y + h, x:x + w].astype(int) - col).max(axis=2) > 60
    cols_ = np.nonzero(d.sum(axis=0) > 1)[0]
    en_w = int(cols_.max() - cols_.min() + 1) if len(cols_) else 0
    ring = np.zeros(src.shape[:2], bool)
    ring[max(0, y - 4):y + h + 4, max(0, x - 4):x + w + 4] = True
    ring[y:y + h, x:x + w] = False
    kept = float((np.abs(src[ring] - out[ring]).max(axis=1) < 20).mean())
    rows.append({"note": s["note"], "t": t, "text_ratio": round(en_h / max(1, jp_h), 2), "fill_w": round(en_w / max(1, w), 3), "en_w": en_w, "box_w": int(w), "box_h": int(h), "size": s["qa"]["size"], "uniform": "fscx" not in s["events"][-1]["tags"], "jp_h": int(jp_h), "en_h": int(en_h),
                 "box_dx": [int(x - sx0), int(x + w - 1 - sx1)], "box_dy": [int(y - sy0), int(y + h - 1 - sy1)], "ring_kept": round(kept, 3)})
    cy0, cy1, cx0, cx1 = max(0, y - 40), min(1080, y + h + 40), max(0, x - 120), min(1920, x + w + 40)
    tiles.append(np.concatenate([src[cy0:cy1, cx0:cx1], out[cy0:cy1, cx0:cx1]], axis=0).astype(np.uint8))
W = max(t.shape[1] for t in tiles)
sheet = np.concatenate([np.pad(t, ((0, 8), (0, W - t.shape[1]), (0, 0))) for t in tiles], axis=0)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{sheet.shape[1]}x{sheet.shape[0]}", "-i", "-", "-q:v", "3",
                str(ep.frames / "box_qa.jpg")], input=sheet.tobytes(), check=True)
ep.write("box_qa.json", rows)
for r in rows:
    print(r)
