"""Speaker evidence from the video's own colour-coded captions -> build/telop_speakers.json.

For videos whose telops are filled in the speaker's colour (white border around a coloured fill),
count, every 0.5 s, the pixels of each speaker's `telop_rgb` that sit next to a white border,
inside `telop_band` [x0, y0, x1, y1] (episode.json top level; optional `telop_bands` list of
{from, to, box} overrides, e.g. when a frame graphic moves the captions). Low-saturation speaker
colours (grey) are matched more tightly and reported as weak. segment_asr.py adds the result to
review.txt as `tel:<code>` so the reviewer sees the caption colour beside the voice labels.
usage: telop_colours.py <episode_dir>
"""
import subprocess

import numpy as np

from fansub_lib import episode_from_argv

W, H, STEP = 960, 540, 0.5
ep = episode_from_argv()
cols = {s: np.array(v["telop_rgb"]) for s, v in ep.cfg["speakers"].items() if "telop_rgb" in v}
grey = {s for s, c in cols.items() if c.max() - c.min() < 40}


def band(t):
    box = ep.cfg["telop_band"]
    for r in ep.cfg.get("telop_bands", []):
        if r["from"] <= t < r["to"]:
            box = r["box"]
    return [v // 2 for v in box]


proc = subprocess.Popen(["ffmpeg", "-v", "error", "-threads", "4", "-i", str(ep.video), "-vf", f"fps={1 / STEP},scale={W}:{H}",
                         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
out, n = [], 0
while True:
    buf = proc.stdout.read(W * H * 3)
    if len(buf) < W * H * 3:
        break
    t = n * STEP
    n += 1
    x0, y0, x1, y1 = band(t)
    f = np.frombuffer(buf, np.uint8).reshape(H, W, 3)[y0:y1, x0:x1].astype(int)
    white = f.min(axis=2) > 232
    near = np.zeros_like(white)
    for d in (2, 3, 4):
        near |= np.roll(white, d, 0) | np.roll(white, -d, 0) | np.roll(white, d, 1) | np.roll(white, -d, 1)
    cand = near & ~white
    counts = {}
    for s, c in cols.items():
        dist = np.abs(f - c).max(axis=2)
        counts[s] = int((cand & (dist < (10 if s in grey else 22))).sum())
    best = max(counts, key=counts.get) if counts else None
    if best and counts[best] >= (500 if best in grey else 150):
        out.append({"t": t, "speaker": best, "px": counts[best], "weak": best in grey, "counts": counts})
proc.wait()
ep.write("telop_speakers.json", {"step": STEP, "frames": n, "hits": out})
print(n, "frames;", len(out), "with a speaker-coloured caption")
