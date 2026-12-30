"""Every-frame change scan of chosen frame regions -> <episode>/build/telops/states.json plus one 960x540 jpg per stable state.

A state ends when any BLOCK x BLOCK pixel block of a region (in the 960x540 scan frame) differs from the state's first frame by more
than THRESHOLD (mean absolute RGB difference). Only the regions named in --regions are compared, so animated areas outside them
are not scanned. The result feeds portrait_signs.py and layout verification.

--regions is a JSON object {name: [x, y, w, h]} in 1920x1080 source coordinates (the scan halves them).
usage: python3 state_scan.py <episode_dir> --regions regions.json [--threshold 14] [--block 20] [--stable 8] [--hwaccel videotoolbox]
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

import numpy as np
from PIL import Image

from fansub_lib import Episode

W, H = 960, 540


def crop(frame, box, block):
    x, y, w, h = (v // 2 for v in box)
    h, w = h // block * block, w // block * block
    return frame[y:y + h, x:x + w].astype(np.int16)


def worst(a, b, block):
    d = np.abs(a - b).mean(axis=2)
    return d.reshape(d.shape[0] // block, block, d.shape[1] // block, block).mean(axis=(1, 3)).max()


def scan_states(frames, regions, threshold, block, stable, save=None, progress=None):
    states, ref, n = [], None, 0
    for frame in frames:
        crops = {k: crop(frame, b, block) for k, b in regions.items()}
        hit = list(regions) if ref is None else [k for k in regions if worst(crops[k], ref[k], block) > threshold]
        if hit:
            ref = crops
            states.append({"first": n, "last": n, "changed": hit})
        else:
            states[-1]["last"] = n
            if n - states[-1]["first"] == stable:
                name = f"{states[-1]['first']:06d}.jpg"
                if save:
                    save(frame, name)
                states[-1]["image"] = name
        n += 1
        if progress and n % 5000 == 0:
            progress(n, states)
    return states, n


def decoded_frames(video, hwaccel):
    accel = ["-hwaccel", hwaccel] if hwaccel else []
    proc = subprocess.Popen(["ffmpeg", "-v", "error", *accel, "-threads", "2", "-i", str(video), "-filter_threads", "2", "-vf", f"scale={W}:{H}",
                             "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    while len(raw := proc.stdout.read(W * H * 3)) == W * H * 3:
        yield np.frombuffer(raw, np.uint8).reshape(H, W, 3)
    if proc.wait():
        sys.exit(f"ffmpeg exit {proc.returncode}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("episode", type=Path)
    p.add_argument("--regions", type=Path, required=True)
    p.add_argument("--threshold", type=float, default=14)
    p.add_argument("--block", type=int, default=20)
    p.add_argument("--stable", type=int, default=8)
    p.add_argument("--hwaccel")
    a = p.parse_args()
    ep = Episode(a.episode)
    regions = json.loads(a.regions.read_text(encoding="utf-8"))
    out = ep.build / "telops"
    states_dir = out / "states"
    states_dir.mkdir(parents=True, exist_ok=True)
    for old in states_dir.glob("*.jpg"):
        old.unlink()
    save = lambda frame, name: Image.fromarray(frame).save(states_dir / name, quality=88)
    progress = lambda n, states: print(f"frame {n} ({n / ep.fps:.0f}s) states {len(states)} stable {sum('image' in s for s in states)}", flush=True)
    states, n = scan_states(decoded_frames(ep.video, a.hwaccel), regions, a.threshold, a.block, a.stable, save, progress)
    for s in states:
        s["start"] = round(s["first"] / ep.fps, 3)
        s["end"] = round((s["last"] + 1) / ep.fps, 3)
    doc = {"frames": n, "fps": ep.fps, "regions": regions, "threshold": a.threshold, "block": a.block, "stable": a.stable, "states": states}
    (out / "states.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
    print(f"done frames {n} states {len(states)} stable {sum('image' in s for s in states)}")


if __name__ == "__main__":
    main()
