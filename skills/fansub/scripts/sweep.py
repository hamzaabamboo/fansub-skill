"""Frame check of the rendered MP4: start, middle and end of every line.

Diffs each frame against the source to find the dialogue block; flags edge clips, intrusion
above layout.card_bottom (if set), and off-centre blocks (>6 px) inside layout.sweep_band
[y0, y1] (default card_bottom-180 .. 1080, without card_bottom the whole frame). Writes build/sweep_report.json and
build/sweep/sheet_NN.jpg (24 line-midpoints per sheet) for viewing every line by eye.
usage: sweep.py <episode_dir>
"""
import json
import subprocess

import numpy as np

from fansub_lib import episode_from_argv

ep = episode_from_argv()
FPS = ep.fps
lay = ep.cfg["layout"]
card = lay.get("card_bottom")
Y0, Y1 = lay["sweep_band"] if "sweep_band" in lay else (max(0, card - 180) // 2 * 2 if card else 0, 1080)
H = Y1 - Y0
timing = ep.read("timing_report.json")["cues"]
mids = {round(((c["disp_start"] + c["disp_end"]) / 2) * FPS) for c in timing}
frames = sorted({round(t * FPS) for c in timing for t in (c["disp_start"] + 0.12, (c["disp_start"] + c["disp_end"]) / 2, c["disp_end"] - 0.12)})


def grab(path):
    want, size, got, n = set(frames), H * 1920 * 3, [], 0
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-threads", "4", "-i", str(path), "-vf", f"crop=1920:{H}:0:{Y0}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    while True:
        buf = proc.stdout.read(size)
        if len(buf) < size:
            break
        if n in want:
            got.append(np.frombuffer(buf, np.uint8).reshape(H, 1920, 3))
        n += 1
    proc.wait()
    return got


out, src = grab(ep.mp4), grab(ep.video)
assert len(out) == len(src) == len(frames), (len(out), len(src), len(frames))
issues, geo = [], []
top = card + 13 - Y0 - 20 if card is not None else 0
for i, n in enumerate(frames):
    d = np.abs(out[i].astype(np.int16) - src[i].astype(np.int16)).max(axis=2) > 90
    ys, xs = np.nonzero(d[top:, :])
    box = None
    if len(ys):
        box = [int(xs.min()), int(ys.min()) + top + Y0, int(xs.max()), int(ys.max()) + top + Y0]
        if box[3] >= 1078 or box[1] <= Y0 + 1 or box[0] <= 3 or box[2] >= 1916:
            issues.append({"t": round(n / FPS, 2), "type": "edge", "box": box})
        if card is not None and box[1] < card + 3:
            issues.append({"t": round(n / FPS, 2), "type": "into_card", "box": box})
        if abs((box[0] + box[2]) / 2 - 960) > 6:
            issues.append({"t": round(n / FPS, 2), "type": "off_centre", "cx": (box[0] + box[2]) / 2})
    geo.append({"t": round(n / FPS, 2), "dialogue_box": box})
ep.write("sweep_report.json", {"frames_checked": len(frames), "issues": issues, "geometry": geo})
sheet_dir = ep.build / "sweep"
sheet_dir.mkdir(exist_ok=True)
for old in sheet_dir.glob("sheet_*.jpg"):
    old.unlink()
idx = [i for i, n in enumerate(frames) if n in mids]
for s in range(0, len(idx), 24):
    img = np.concatenate([out[i][::2, ::2] for i in idx[s:s + 24]], axis=0)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{img.shape[1]}x{img.shape[0]}", "-i", "-", "-q:v", "4", str(sheet_dir / f"sheet_{s // 24:02d}.jpg")], input=img.tobytes(), check=True)
print("frames", len(frames), "issues", len(issues), "sheets", (len(idx) + 23) // 24)
for x in issues[:30]:
    print(x)
