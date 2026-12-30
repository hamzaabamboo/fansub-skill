"""Red/green check for boxed plate text, on EVERY frame of each cover's span.

For every sign whose note matches `<regex>` (default "plate_"): renders its whole span once with mpv/libass
(cached by ASS content + span in build/plate_cache/) and the same span without subtitles through the same mpv
encode, so source and render frames share one frame grid, decodes both, and per frame
checks:
  over     cover box pixels outside the measured walls: source pixels on the cover's edge that differ from
           the cover colour by > 40 while the pixel just outside does too and is closer to them than the cover
           colour is (the cover ran onto the surroundings; a glyph tip on the cover's edge with band continuing
           outside it is inside the walls) -> must be 0
  ring     share of the 4-px ring around the cover unchanged between source and render -> must be 1.0
  fill     English ink width / cover width -> must be >= FILL (the text fills the box with sensible padding)
Prints one row per sign (worst frame) and exits 1 when any sign fails.
usage: run.sh plate_check.py <episode_dir> [regex] [fill]
"""
import hashlib
import json
import re
import subprocess
import sys

import numpy as np

from fansub_lib import colour_rgb, episode_from_argv

ep = episode_from_argv()
pat = re.compile(sys.argv[2] if len(sys.argv) > 2 else "plate_")
FILL = float(sys.argv[3]) if len(sys.argv) > 3 else 0.85
cache = ep.build / "plate_cache"
cache.mkdir(exist_ok=True)
signs = [s for s in ep.read("telop_signs.json") if pat.search(s["note"])]
ass_hash = hashlib.sha1(ep.ass.read_bytes()).hexdigest()[:12]
for stale in cache.glob("*.mkv"):
    if not stale.name.startswith((f"r_{ass_hash}_", "src_")):
        stale.unlink()


def frames(path, start, dur, crop):
    x, y, w, h = crop
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(path), "-t", f"{dur:.3f}", "-vf", f"crop={w}:{h}:{x}:{y}",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).astype(np.int16)


def rendered(start, end):
    out = cache / f"r_{ass_hash}_{start:.3f}_{end:.3f}.mkv"
    if not out.exists():
        subprocess.run(["mpv", "--no-config", "--really-quiet", f"--start={start:.3f}", f"--length={end - start:.3f}", f"--sub-file={ep.ass}", "--sub-ass=yes",
                        f"--sub-fonts-dir={ep.fonts}", "--no-audio", "--ovc=libx264", "--ovcopts=crf=0,preset=ultrafast", "-o", str(out), str(ep.video)], check=True)
    return out


def source(start, end):
    out = cache / f"src_{start:.3f}_{end:.3f}.mkv"
    if not out.exists():
        subprocess.run(["mpv", "--no-config", "--really-quiet", f"--start={start:.3f}", f"--length={end - start:.3f}", "--sid=no", "--no-audio",
                        "--ovc=libx264", "--ovcopts=crf=0,preset=ultrafast", "-o", str(out), str(ep.video)], check=True)
    return out


fail = 0
spans = {}
for s in signs:
    spans.setdefault((round(s["start"], 3), round(s["end"], 3)), []).append(s)
for (a, b), group in sorted(spans.items()):
    r_path, s_path = rendered(a, b), source(a, b)
    for s in group:
        shape = next(e for e in s["events"] if "shape" in e)
        m = re.search(r"pos\((-?\d+),(-?\d+)\).*?\\1c(&H[0-9A-F]+&)", shape["tags"])
        x, y, col = int(m.group(1)), int(m.group(2)), colour_rgb(m.group(3))
        w, h = shape["shape"][0], shape["shape"][1]
        cx, cy = max(0, x - 6), max(0, y - 6)
        crop = (cx // 2 * 2, cy // 2 * 2, (w + 12) // 2 * 2, (h + 12) // 2 * 2)
        src, out = frames(s_path, 0, b - a, crop), frames(r_path, 0, b - a, crop)
        n = len(src)
        if n == 0 or n != len(out):
            fail += 1
            print(f"RED   {s['note'][-12:]:>14} {a:7.2f}-{b:7.2f} source frames {n}, rendered frames {len(out)}")
            continue
        ox, oy = x - crop[0], y - crop[1]
        worst = {"over": 0, "ring": 1.0, "fill": 1.0}
        for k in range(n):
            sf, of = src[k], out[k]
            inner = np.concatenate([sf[oy, ox:ox + w], sf[oy + h - 1, ox:ox + w], sf[oy:oy + h, ox], sf[oy:oy + h, ox + w - 1]])
            outer = np.concatenate([sf[oy - 1, ox:ox + w], sf[oy + h, ox:ox + w], sf[oy:oy + h, ox - 1], sf[oy:oy + h, ox + w]])
            off = np.abs(inner - col).max(axis=1)
            over = int(((off > 40) & (np.abs(outer - col).max(axis=1) > 40) & (np.abs(inner - outer).max(axis=1) < off)).sum())
            ring = np.zeros(sf.shape[:2], bool)
            ring[max(0, oy - 4):oy + h + 4, max(0, ox - 4):ox + w + 4] = True
            ring[oy:oy + h, ox:ox + w] = False
            kept = float((np.abs(sf[ring] - of[ring]).max(axis=1) < 20).mean())
            ink = np.abs(of[oy:oy + h, ox:ox + w] - col).max(axis=2) > 60
            cols = np.nonzero(ink.sum(axis=0) > 1)[0]
            fill = (cols.max() - cols.min() + 1) / w if len(cols) else 0.0
            worst = {"over": max(worst["over"], over), "ring": min(worst["ring"], kept), "fill": min(worst["fill"], fill)}
        bad = worst["over"] > 0 or worst["ring"] < 1.0 or worst["fill"] < FILL
        fail += bad
        print(f"{'RED  ' if bad else 'GREEN'} {s['note'][-12:]:>14} {a:7.2f}-{b:7.2f} frames {n:3d} over {worst['over']:3d}px ring {worst['ring']:.3f} fill {worst['fill']:.2f}")
print(f"{len(signs) - fail}/{len(signs)} green")
sys.exit(1 if fail else 0)
