"""Render subtitle preview frames from the current ASS (no full render needed).

usage: preview.py <episode_dir> <seconds> [<seconds> ...] [--crop y:h] [--name out] [--ass file.ass]
Writes build/frames/<name>.jpg (stacked, half size) and prints its path.
"""
import subprocess
import sys

from fansub_lib import episode_from_argv, mpv_frame

ep = episode_from_argv()
args = sys.argv[2:]
crop, name, ass, times = None, "preview", None, []
while args:
    a = args.pop(0)
    if a == "--crop":
        crop = args.pop(0)
    elif a == "--name":
        name = args.pop(0)
    elif a == "--ass":
        ass = args.pop(0)
    else:
        times.append(a)
ep.frames.mkdir(parents=True, exist_ok=True)
paths = [mpv_frame(ep, t, ep.frames / f"pv_{name}_{t}.png", ass=ass) for t in times]
y, h = (crop.split(":") if crop else ("0", "1080"))
inputs = sum([["-i", str(p)] for p in paths], [])
chain = "".join(f"[{i}]crop=1920:{h}:0:{y},scale=960:-1[v{i}];" for i in range(len(paths)))
stack = "".join(f"[v{i}]" for i in range(len(paths))) + (f"vstack=inputs={len(paths)}" if len(paths) > 1 else "null")
out = ep.frames / f"{name}.jpg"
subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", chain + stack, "-q:v", "3", str(out)], check=True)
print(out)
