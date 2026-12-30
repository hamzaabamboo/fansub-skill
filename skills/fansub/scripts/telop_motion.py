"""Per-frame motion of the video's own captions -> build/telop_motion.json, and English signs that follow it.

Measure (CLI): episode.json `telop.motion` {JP: {"ink": [[r, g, b], ...] | "bright", "tol": int, "ref": seconds}} names
captions whose lettering zooms, drifts, blurs or fades for its whole life. Every frame of the caption's tracked span
(build/telops_tracked.json, PAD seconds either side) is decoded inside its box. Lettering pixels are those within `tol`
(max channel difference) of an ink colour, or brighter than `tol` for "bright" (lettering fading up from black).
- Opacity and blur: every frame is matched against the reference lettering. On an ink-likeness map
  (brightness, or closeness to the ink colours within 2 x tol) at half resolution, the reference is shifted by the fitted
  drift and zoom (about the fitted centre), blurred with each Gaussian sigma in SIGMAS, scaled by the least-squares opacity, and the sigma with the smallest
  residual wins. A frame is settled (opacity 1, blur 0) when its ink >= SETTLED x the span median and the fitted sigma
  <= SHARP_SIGMA.
- Path: horizontal centre and width of the lettering (1st..99th percentile bounds) are fitted, quadratic in frame number,
  over the settled frames (a provisional fit over the ink-settled frames aligns the blur search). The vertical centre
  stays at the reference frame `ref`.
Apply (--apply): each tracked sign in build/telop_signs.json gets timed events, one per run of identical parameters:
\\pos follows the fitted centre, \\fs (and \\bord) the width ratio about the lettering's centre, \\alpha and \\blur
the fitted opacity and sigma. The sign keeps `motion_follow` (per run: frames, expected English anchor, scale, opacity,
blur) for the gate. Run after telop_signs.py and before build.py.
usage: run.sh telop_motion.py <episode_dir> [--apply]
"""
import re
import sys

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from fansub_lib import decode_box, episode_from_argv

PAD = 0.7
SETTLED = 0.9
MIN_ALPHA = 0.04
SHARP_SIGMA = 2
SIGMAS = (0, 1, 2, 3, 4, 6, 8, 10, 13, 16, 20, 25)


def ink_mask(frame, colours, tol):
    f = frame.astype(np.int16)
    if colours == "bright":
        return f.max(-1) > tol
    return np.logical_or.reduce([np.abs(f - np.array(c, np.int16)).max(-1) <= tol for c in colours])


def inkness(frame, colours, tol):
    f = frame[::2, ::2].astype(np.float32)
    if colours == "bright":
        return f.max(-1) / 255
    return np.max([np.clip(1 - np.abs(f - np.array(c, np.float32)).max(-1) / (2 * tol), 0, 1) for c in colours], axis=0)


def gaussian(img, sigma):
    if sigma <= 0:
        return img
    r = int(3 * sigma) + 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    pad = np.pad(img, r, mode="edge")
    rows = sliding_window_view(pad, 2 * r + 1, axis=1) @ k
    return sliding_window_view(rows, 2 * r + 1, axis=0) @ k


def bounds(mask):
    ys, xs = np.nonzero(mask)
    if len(xs) < 50:
        return None
    x0, x1 = np.percentile(xs, [1, 99])
    y0, y1 = np.percentile(ys, [1, 99])
    return float(x0), float(y0), float(x1), float(y1)


def warp(img, cx, cy, dx, scale):
    h, w = img.shape
    xs = (np.arange(w) - cx - dx) / scale + cx
    ys = (np.arange(h) - cy) / scale + cy
    rows = np.array([np.interp(xs, np.arange(w), r, left=0, right=0) for r in img])
    return np.array([np.interp(ys, np.arange(h), c, left=0, right=0) for c in rows.T]).T


def fit_entry(level, ref_level, centre, dx, scale):
    shifted = warp(ref_level, centre[0] / 2, centre[1] / 2, dx / 2, scale)
    best = (np.inf, 0.0, 0.0)
    for sigma in SIGMAS:
        b = gaussian(shifted, sigma / 2)
        alpha = float(np.clip((level * b).sum() / max(1e-6, (b * b).sum()), 0, 1))
        best = min(best, (float(((level - alpha * b) ** 2).sum()), alpha, float(sigma)))
    return best[1], best[2]


def fit_path(settled):
    k = np.array([r["frame"] for r in settled], float)
    cx = np.array([(r["box"][0] + r["box"][2]) / 2 for r in settled])
    wd = np.array([r["box"][2] - r["box"][0] for r in settled])
    fx, fw = np.polyfit(k, cx, 2), np.polyfit(k, wd, 2)
    return fx, fw, k, (float(np.abs(np.polyval(fx, k) - cx).max()), float(np.abs(np.polyval(fw, k) - wd).max()))


def measure(ep):
    tracked = {r["jp"]: r for r in ep.read("telops_tracked.json")}
    out = {}
    for jp, m in ep.cfg["telop"]["motion"].items():
        row, tol = tracked[jp], m.get("tol", 40)
        x, y, w, h = row["box"]
        w, h = w // 2 * 2, h // 2 * 2
        a = max(0.0, row["start"] - PAD)
        frames = decode_box(ep, x, y, w, h, a, row["end"] + PAD)
        first = int(np.ceil(a * ep.fps - 1e-6))
        rows = []
        for i, f in enumerate(frames):
            bd = bounds(ink_mask(f, m["ink"], tol))
            rows.append({"frame": first + i, "ink": int(ink_mask(f, m["ink"], tol).sum()),
                         **({"box": [round(bd[0] + x, 1), round(bd[1] + y, 1), round(bd[2] + x, 1), round(bd[3] + y, 1)]} if bd else {})})
        ref_i = round(m["ref"] * ep.fps) - first
        ref = rows[ref_i]
        lo, hi = row["start"] * ep.fps, row["end"] * ep.fps
        span = [r for r in rows if lo <= r["frame"] < hi and "box" in r]
        floor = SETTLED * float(np.median([r["ink"] for r in span]))
        fx, fw, k, resid = fit_path([r for r in span if r["ink"] >= floor])
        ref_level = inkness(frames[ref_i], m["ink"], tol)
        centre = (np.polyval(fx, ref["frame"]) - x, (ref["box"][1] + ref["box"][3]) / 2 - y)
        for i, r in enumerate(rows):
            dx = np.polyval(fx, r["frame"]) - np.polyval(fx, ref["frame"])
            scale = np.polyval(fw, r["frame"]) / np.polyval(fw, ref["frame"])
            alpha, blur = fit_entry(inkness(frames[i], m["ink"], tol), ref_level, centre, dx, scale)
            sharp = r["ink"] >= floor and blur <= SHARP_SIGMA
            r["alpha"], r["blur"] = (1.0, 0.0) if sharp else (round(alpha, 3), blur)
            r["settled"] = sharp
        fx, fw, k, resid = fit_path([r for r in span if r["settled"]])
        out[jp] = {"ref": ref, "frames": rows, "fit_x": fx.tolist(), "fit_w": fw.tolist(),
                   "settled": [int(k.min()), int(k.max())], "residual_px": [round(resid[0], 2), round(resid[1], 2)]}
        moving = [(r["frame"], r["alpha"], r["blur"]) for r in rows if lo - 12 <= r["frame"] < hi and not r["settled"]]
        print(f"{jp[:16]} settled {len(k)} ({int(k.min())}-{int(k.max())}) x {np.polyval(fx, k.min()):.1f}->{np.polyval(fx, k.max()):.1f} "
              f"width {np.polyval(fw, k.min()):.1f}->{np.polyval(fw, k.max()):.1f} residual x {resid[0]:.2f} w {resid[1]:.2f}px; "
              f"unsettled (frame, alpha, sigma) {moving}")
    ep.write("telop_motion.json", out)


def frame_params(track, k):
    ref = track["ref"]
    row = next((r for r in track["frames"] if r["frame"] == k), None)
    if row is None or row["alpha"] < MIN_ALPHA:
        return None
    rk = ref["frame"]
    ref_centre = (float(np.polyval(track["fit_x"], rk)), (ref["box"][1] + ref["box"][3]) / 2)
    scale = float(np.polyval(track["fit_w"], k) / np.polyval(track["fit_w"], rk))
    return (float(np.polyval(track["fit_x"], k)), ref_centre[1]), ref_centre, scale, row["alpha"], row["blur"]


def follow(ep):
    tracks = ep.read("telop_motion.json")
    signs = ep.read("telop_signs.json")
    for sign in signs:
        track = tracks.get(sign.get("jp"))
        if not track:
            continue
        first, last = round(sign["start"] * ep.fps + 0.25), round(sign["end"] * ep.fps + 0.25)
        runs = []
        for k in range(first, last):
            p = frame_params(track, k)
            if p is None:
                continue
            (cx, cy), (rx, ry), s, alpha, blur = p
            events = []
            for e in sign["events"]:
                m = re.search(r"\\pos\((-?[\d.]+),(-?[\d.]+)\)", e["tags"])
                ax, ay = float(m[1]), float(m[2])
                tags = e["tags"].replace(m[0], f"\\pos({cx + (ax - rx) * s:.1f},{cy + (ay - ry) * s:.1f})")
                tags = re.sub(r"\\fs([\d.]+)", lambda f: f"\\fs{float(f[1]) * s:.2f}", tags, count=1)
                tags = re.sub(r"\\bord([\d.]+)", lambda b: f"\\bord{float(b[1]) * s:.2f}", tags, count=1)
                tags = re.sub(r"\\fad\([^)]*\)", "", tags) + f"\\alpha&H{round(255 * (1 - alpha)):02X}&" + (f"\\blur{blur:g}" if blur else "")
                events.append({**e, "tags": tags})
            expect = {"centre": [round(cx + (sign["qa"]["pos"][0] - rx) * s, 1), round(cy + (sign["qa"]["pos"][1] - ry) * s, 1)],
                      "scale": round(s, 4), "alpha": alpha, "blur": blur}
            if runs and [e["tags"] for e in runs[-1]["events"]] == [e["tags"] for e in events]:
                runs[-1]["frames"][1] = k + 1
            else:
                runs.append({"frames": [k, k + 1], "events": events, "expect": expect})
        sign["events"] = [{**e, "start": round((r["frames"][0] - 0.25) / ep.fps, 4), "end": round((r["frames"][1] - 0.25) / ep.fps, 4)}
                          for r in runs for e in r["events"]]
        sign["motion_follow"] = [{"frames": r["frames"], **r["expect"]} for r in runs]
        print(f"{sign['jp'][:16]} {last - first} frames -> {len(runs)} runs, {len(sign['events'])} events")
    ep.write("telop_signs.json", signs)


if __name__ == "__main__":
    episode = episode_from_argv()
    follow(episode) if "--apply" in sys.argv else measure(episode)
