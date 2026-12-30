"""Rendered motion of translated captions against the measured motion of the source lettering. Library of gate.py."""
import math
import re
import subprocess

import numpy as np

from fansub_lib import colour_rgb

def frames(path, y, h):
    raw = subprocess.check_output(["ffmpeg", "-v", "quiet", "-threads", "2", "-filter_threads", "2", "-i", str(path),
                                   "-vf", f"crop=1920:{h}:0:{y},setpts=N/(30*TB)", "-fps_mode", "passthrough",
                                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    return np.frombuffer(raw, np.uint8).reshape(-1, h, 1920, 3).astype(np.int16)


def shifted(profile, dx):
    out = np.zeros_like(profile)
    if dx < 0:
        out[:dx] = profile[-dx:]
    elif dx > 0:
        out[dx:] = profile[:-dx]
    else:
        out[:] = profile
    return out


def verify_slide(sign, rate, rendered_clip):
    track = sign["motion_track"]
    first = track["first"]
    steps = track["offsets"]
    settle = first + len(steps)
    start_frame = first - 1
    a, b = (start_frame - 0.5) / rate, (settle + 4) / rate
    y = max(0, math.floor((sign["qa"]["pos"][1] - sign["qa"]["size"] * 1.3 - 12) / 2) * 2)
    h = math.ceil((sign["qa"]["pos"][1] + 20 - y) / 2) * 2
    rendered, original = (frames(path, y, h) for path in rendered_clip(a, b))
    fills = {
        tag
        for event in sign["events"] if event["layer"] == 9
        for tag in re.findall(r"\\1c(&H[0-9A-Fa-f]{8}&)", event["tags"] + event.get("text", ""))
    }
    if len(fills) > 1:
        palette = [colour_rgb(tag) for tag in sorted(fills)]
        profiles = np.array([
            ((np.abs(overlay - source).max(2) > 22) & np.logical_or.reduce([
                np.abs(overlay - fill).max(2) < 30 for fill in palette
            ])).sum(0)
            for overlay, source in zip(rendered, original)
        ], dtype=float)
    else:
        profiles = (np.abs(rendered - original).max(3) > 35).sum(1).astype(float)
    ref = profiles[settle - start_frame]
    bad = []
    for i, (dx, blur) in enumerate(steps):
        frame = first + i
        observed = profiles[frame - start_frame]
        if blur:
            kernel = np.ones(2 * math.ceil(blur) + 1)
            expected_ref = np.convolve(ref, kernel / len(kernel), mode="same")
        else:
            expected_ref = ref
        expected = shifted(expected_ref, dx)
        if expected.sum() < 20:
            if observed.sum() >= 100:
                bad.append(f'{frame} {sign["note"]}: {observed.sum():.0f} pixels before title crossed frame edge')
            continue
        strength = np.linalg.norm(observed)
        if strength == 0:
            bad.append(f'{frame} {sign["note"]}: missing translated pixels')
            continue

        def score(d):
            test = shifted(expected_ref, d)
            return float(np.dot(test, observed) / max(1, np.linalg.norm(test) * strength))

        found = max(range(dx - 8, dx + 9), key=score)
        if abs(found - dx) > 3 or score(found) < 0.70:
            bad.append(f'{frame} {sign["note"]}: expected {dx:+d}px, measured {found:+d}px, score {score(found):.2f}')
    return bad, len(steps)


def verify_follow(sign, rate, rendered_clip, style_size):
    """Rendered English of a motion-tracked caption (telop_motion.py) against its fitted path, on every opaque sharp frame."""
    runs = [r for r in sign["motion_follow"] if r["alpha"] >= 0.9 and not r["blur"]]
    if not runs:
        return [], 0
    first, last = runs[0]["frames"][0], runs[-1]["frames"][1]
    a, b = (first - 0.5) / rate, (last - 0.5) / rate
    an = int(re.search(r"\\an(\d)", sign["events"][0]["tags"])[1])
    _, y_anchor = sign["qa"]["pos"]
    reach = style_size * 1.15 * max(r["scale"] for r in runs)
    y0 = max(0, int(y_anchor - (reach if an <= 3 else 8)) // 2 * 2)
    y1 = min(1080, int(y_anchor + (8 if an <= 3 else reach) + 1) // 2 * 2 + 2)
    rendered, original = (frames(path, y0, y1 - y0) for path in rendered_clip(a, b))
    measured = {}
    for r in runs:
        for k in range(r["frames"][0], r["frames"][1]):
            i = k - first
            if i >= len(rendered):
                continue
            cols = np.nonzero((np.abs(rendered[i] - original[i]).max(2) > 35).sum(0))[0]
            if len(cols) < 10:
                measured[k] = None
                continue
            measured[k] = (r, (cols[0] + cols[-1]) / 2, cols[-1] - cols[0])
    ok = [m for m in measured.values() if m]
    ref = min(ok, key=lambda m: abs(m[0]["scale"] - 1))
    unit = ref[2] / ref[0]["scale"]
    bad = []
    for k, m in measured.items():
        if m is None:
            bad.append(f'{k} {sign["note"]}: English missing')
            continue
        r, cx, width = m
        if abs(cx - r["centre"][0]) > 3 or abs(width / (unit * r["scale"]) - 1) > 0.02:
            bad.append(f'{k} {sign["note"]}: centre {cx:.1f} expected {r["centre"][0]:.1f}, width {width} expected {unit * r["scale"]:.0f}')
    return bad, len(measured)
