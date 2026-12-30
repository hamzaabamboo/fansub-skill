"""Release gate: exits 1 when any check fails; render.py runs it first and refuses on failure.

Checks, each printed as passed/total:
  plates     plate_check.py on the current ASS (every frame of every plate cover) is all green
  stacked    no two caption signs overlap on screen at the same time; boxed replacements (plates)
             compare their cover rectangles, other signs the stacked rule of telop_signs.py
  coverage   rerun the OCR matcher; every reading is translated, reviewed non-text, or an approved drop
  cps        every displayed English line is <= 20 characters per second; each continuous caption's
             identical entry frames and its settled text count as one line. A line listed in
             episode.json `cps_kept` (wording somebody asked to keep) is printed, not failed
  contrast   every speaker's EN fill and JP `sung` colour against its `edge` outline has WCAG
             contrast >= CONTRAST (3.0, WCAG non-text minimum; white on white is 1.0), and every caption sign's
             fill (\\1c) against its outline (\\3c)
  colour     solid fill and outline pixels in paired mpv cuts differ by at most 6 ΔE2000 per sign
  card_size  every caption of a `telop.match_source` kind has its size measured from the source lettering and
             its one-line English fits the measured width at >= the minimum caption size
  scale      all ASS styles and dialogue events use 100% horizontal and vertical scaling
  entry      every frame of every slide-in (`entry_offsets`): the English's x shift in the real mpv encode of
             the span (render minus source = English pixels, column profile matched against the settled frame) equals
             the source lettering's shift (template match within ±60 px of the stored offset) within ENTRY_PX (2); prints source/render/residual per frame
usage: run.sh gate.py <episode_dir>
"""
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from fansub_lib import SKILL, colour_rgb, episode_from_argv
from caption_repeat import visible_repetitions
from gate_motion import verify_follow, verify_slide
from gate_layout import verify_collisions, verify_layout
from gate_colour import LIMIT, compare
from telop_measure import Measure

CPS = 20.0
CONTRAST = 3.0
ENTRY_PX = 2
ep = episode_from_argv()
results = []


def check(name, failures, total):
    results.append((name, total - len(failures), total))
    print(f"{'PASS' if not failures else 'FAIL'} {name:9} {total - len(failures)}/{total}")
    for f in failures:
        print("     ", f)


def ass_seconds(t):
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def plates():
    out = subprocess.run([sys.executable, str(SKILL / "scripts" / "plate_check.py"), str(ep.root)], capture_output=True, text=True)
    rows = [l for l in out.stdout.splitlines() if l.startswith(("RED", "GREEN"))]
    bad = [l for l in rows if l.startswith("RED")]
    if out.returncode and not bad:
        bad.append(out.stderr.strip()[-300:] or "plate check exited before reporting a failure")
    for row in rows:
        print(f"      {row}")
    check("plates", bad, max(1, len(rows)))


def rect(s):
    q = s["qa"]
    if q["replace"]:
        return q["box"]
    w, h = q["box"][2], q["size"] * q["lines"] * 1.2
    x, y = q["pos"][0] - w / 2, q["pos"][1] - {1: h, 2: h, 3: h, 4: h / 2, 5: h / 2, 6: h / 2}.get(q["an"], 0)
    return [x, y, w, h]


def stacked(signs):
    bad, pairs = [], 0
    for i, a in enumerate(signs):
        for b in signs[i + 1:]:
            if a["end"] <= b["start"] + 0.05 or b["end"] <= a["start"] + 0.05:
                continue
            pairs += 1
            ra, rb = rect(a), rect(b)
            if ra[0] < rb[0] + rb[2] and rb[0] < ra[0] + ra[2] and ra[1] < rb[1] + rb[3] and rb[1] < ra[1] + ra[3]:
                bad.append(f'{a["start"]:.2f} {a["note"]} | {b["start"]:.2f} {b["note"]}')
    check("stacked", bad, pairs)


def coverage():
    subprocess.run([sys.executable, str(SKILL / "scripts" / "telop_coverage.py"), str(ep.root)], check=True)
    scan = ep.read("telop_coverage.json")
    items = scan["items"]
    bad = [f'{m["first"]:.1f}s x{m["seconds"]} {m["box"]} {m["text"]}' for m in items
           if not m["dropped"]]
    print(f"      {scan['translated']} translated OCR observations; {sum(m['dropped'] for m in items)} out-of-scope readings")
    check("coverage", bad, scan["translated"] + len(items))


def cps(signs):
    bad, total = [], 0
    for line in ep.ass.read_text(encoding="utf-8").splitlines():
        if not line.startswith("Dialogue:"):
            continue
        f = line.split(",", 9)
        if f[3] not in ("EN", "Overlap"):
            continue
        text = re.sub(r"{[^}]*}|\\N", " ", f[9]).strip()
        dur = ass_seconds(f[2]) - ass_seconds(f[1])
        total += 1
        if len(text) / max(dur, 1e-3) > CPS:
            bad.append(f"dialogue {f[1]} {len(text) / dur:.1f} cps {text}")
    def caption_text(sign):
        text = " ".join(dict.fromkeys(re.sub(r"{[^}]*}|\\N", " ", e["text"]) for e in sign["events"]
                                      if "text" in e and not e["style"].endswith("_Rim")))
        return re.sub(r"\s+", " ", text).strip()

    entries = {}
    for s in signs:
        if "entry_parent" in s:
            entries.setdefault((s["jp"], s["entry_parent"], caption_text(s)), []).append(s)
    for s in signs:
        if "entry_parent" in s:
            continue
        en, start = caption_text(s), s["start"]
        for frame in sorted(entries.pop((s["jp"], s["start"], en), []), key=lambda e: e["start"], reverse=True):
            if frame["end"] != start:
                total += 1
                bad.append(f'caption {frame["start"]:.2f} disconnected entry {en}')
            else:
                start = frame["start"]
        dur = s["end"] - start
        total += 1
        if len(en) / max(dur, 1e-3) > CPS:
            bad.append(f'caption {s["start"]:.2f} {len(en) / dur:.1f} cps {en}')
    for frames in entries.values():
        for frame in frames:
            total += 1
            bad.append(f'caption {frame["start"]:.2f} missing settled caption {caption_text(frame)}')
    kept = set(ep.cfg.get("cps_kept", []))
    waived = [b for b in bad if b.split(" cps ", 1)[-1] in kept]
    check("cps", [b for b in bad if b not in waived], total)
    for b in waived:
        print("      wording kept over the limit on request:", b)


def luminance(ass):
    c = colour_rgb(ass) / 255
    lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast():
    bad, total, lows = [], 0, []
    for name, sp in ep.cfg["speakers"].items():
        for line, key in (("EN", "fill"), ("JP", "sung")):
            a, b = luminance(sp.get(key, "&H00FFFFFF&")), luminance(sp["edge"])
            ratio = (max(a, b) + 0.05) / (min(a, b) + 0.05)
            total += 1
            lows.append((ratio, f"{name} {line}"))
            if ratio < CONTRAST:
                bad.append(f"{name} {line} {sp.get(key)} on {sp['edge']} = {ratio:.2f}")
    source_lows, source_total = [], 0
    for s in SIGNS:
        for e in s["events"]:
            m1, m3 = re.findall(r"\\1c(&H[0-9A-F]{8}&)", e.get("tags", "") + e.get("text", "")), re.search(r"\\3c(&H[0-9A-F]{8}&)", e.get("tags", ""))
            if "text" not in e or not m1 or not m3 or "\\bord0" in e["tags"]:
                continue
            for fill in m1:
                a, b = luminance(fill), luminance(m3.group(1))
                ratio = (max(a, b) + 0.05) / (min(a, b) + 0.05)
                source_total += 1
                lows.append((ratio, f"caption {s['start']:.1f} {s['jp'][:12]}"))
                if ratio < CONTRAST:
                    source_lows.append(f"caption {s['start']:.2f} {s['jp'][:20]} {fill} on {m3.group(1)} = {ratio:.2f}")
    check("contrast", bad, total)
    print(f"      source contrast report: {len(source_lows)}/{source_total} below {CONTRAST}")
    for low in source_lows:
        print("      ", low)
    print(f"      threshold {CONTRAST}; lowest " + ", ".join(f"{n} {r:.2f}" for r, n in sorted(lows)[:3]))


def card_size(signs):
    bad = [f'{s["start"]:.2f} {s["qa"]["size_source"]} {s["note"]}' for s in signs if s["qa"].get("size_source") in ("unmeasured", "width_limited")]
    check("card_size", bad, sum(1 for s in signs if s["qa"].get("size_source", "rule") != "rule"))


def min_size(signs):
    low = ep.cfg["telop"]["size"][1]
    sized = [s for s in signs if "entry_parent" not in s and not s["qa"]["replace"] and not s["qa"].get("logo_word_size")]
    bad = [f'{s["start"]:.2f} fs{s["qa"]["size"]} < {low} {s["note"]}' for s in sized if s["qa"]["size"] < low]
    check("min_size", bad, len(sized))


def scale():
    bad, total, override_count = [], 0, 0
    tags = re.compile(r"\\fsc[xy]([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)", re.IGNORECASE)
    for line in ep.ass.read_text(encoding="utf-8").splitlines():
        if line.startswith("Style:"):
            fields = line.split(",")
            values = tuple(map(float, fields[11:13]))
            label = fields[0]
        elif line.startswith("Dialogue:"):
            fields = line.split(",", 9)
            values = tuple(float(v) for block in re.findall(r"\{[^}]*\}", fields[9]) for v in tags.findall(block))
            override_count += bool(values)
            label = f"{fields[1]} {fields[3]} {fields[9]}"
        else:
            continue
        total += 1
        if any(v != 100 for v in values):
            bad.append(label)
    print(f"      {override_count} dialogue events with scale overrides")
    check("scale", bad, total)


def frame_at(path, t, offset=0.0):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t - offset:.4f}", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(1080, 1920, 3).astype(int)


def english_profile(clip, a, t, x0, x1, y0, y1):
    """English pixels at t as a column profile: the real mpv encode of the span with subtitles minus the same mpv
    encode without them, so both frames come from one frame grid."""
    diff = np.abs(frame_at(clip[0], t, a) - frame_at(clip[1], t, a)).max(axis=2)[y0:y1, x0:x1] > 30
    return diff.sum(axis=0).astype(float)


def best_shift(prof, ref):
    prof, ref = prof - prof.mean(), ref - ref.mean()
    n = len(ref)
    scores = {k: float((prof[max(0, k):n + min(0, k)] * ref[max(0, -k):n - max(0, k)]).sum()) for k in range(-330, 331)}
    return max(scores, key=scores.get)


def rendered_clip(a, b, ass=None, directory=None):
    d = directory or ep.build / "gate_frames"
    d.mkdir(exist_ok=True)
    ass = ass or ep.ass
    h = __import__("hashlib").sha1(ass.read_bytes()).hexdigest()[:12]
    outs = []
    for name, subs in ((f"r_{h}", [f"--sub-file={ass}", "--sub-ass=yes", f"--sub-fonts-dir={ep.fonts}"]), ("s", ["--sid=no"])):
        out = d / f"{name}_{a:.3f}_{b:.3f}.mkv"
        if not out.exists():
            subprocess.run(["mpv", "--no-config", "--really-quiet", f"--start={a:.3f}", f"--end={b:.3f}", *subs, "--no-audio", "--ovc=libx264",
                            "--ovcopts=crf=0,preset=ultrafast,threads=2", "-o", str(out), str(ep.video)], check=True)
        outs.append(out)
    return outs


def entry(signs):
    bad, total = [], 0
    for s in signs:
        if s.get("motion_follow"):
            failures, frames = verify_follow(s, RATE, rendered_clip, s["qa"]["size"])
            bad.extend(failures)
            total += frames
            print(f"      follow {s['note'][:32]} {frames - len(failures)}/{frames} frames on the tracked path")
            continue
        if s.get("motion_track") and "entry_parent" not in s:
            failures, frames = verify_slide(s, RATE, rendered_clip)
            bad.extend(failures)
            total += frames
            continue
        if not s.get("entry_offsets") or " entry " in s["note"]:
            continue
        x, y, w, h = rect(s)
        x0, x1, y0, y1 = max(0, int(x) - 340), min(1920, int(x + w) + 340), max(0, int(y)), min(1080, int(y + h))
        a = max(0.0, s["entry_offsets"][0][0] - 0.2)
        clip = rendered_clip(a, s["start"] + 1.0)
        settled = s["start"] + 0.5 - 0.5 / RATE
        ref = english_profile(clip, a, settled, x0, x1, y0, y1)
        box = next(r["box"] for r in TRACKED if r["jp"] == s["jp"] and abs(r["end"] - s["end"]) < 0.05)
        for t, d, *_ in s["entry_offsets"]:
            tm = t - 0.25 / RATE
            src = MEASURE.shift_x(round(tm, 4), settled, *box, s["qa"]["fill"], lo=d - 60, hi=d + 60)[0]
            got = best_shift(english_profile(clip, a, tm, x0, x1, y0, y1), ref)
            total += 1
            print(f"      entry {s['note'][:28]} {tm:7.3f} source {src:+4d} (stored {d:+4d}) render {got:+4d} residual {got - src:+d}")
            if abs(got - src) > ENTRY_PX or abs(src - d) > ENTRY_PX:
                bad.append(f"{tm:.3f} {s['note']} source {src} stored {d} render {got}")
    check("entry", bad, total)


num, den = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", str(ep.video)],
                          capture_output=True, text=True, check=True).stdout.strip().split("/")
RATE = int(num) / int(den)
signs = SIGNS = ep.read("telop_signs.json")
TRACKED = ep.read("telops_tracked.json")
MEASURE = Measure(ep)


def colours(signs, ass=None, baseline=None, evidence=None):
    settled = [s for s in signs if "entry_parent" not in s]
    prior = [s for s in baseline if "entry_parent" not in s] if baseline is not None else None
    if prior is not None and [s["note"] for s in prior] != [s["note"] for s in settled]:
        raise ValueError("baseline sign instances do not match current typesetting")
    @contextmanager
    def cut(a, b):
        with tempfile.TemporaryDirectory(dir=ep.build) as directory:
            yield rendered_clip(a, b, ass, Path(directory))

    logo_sizes = []
    rows = compare(settled, RATE, cut, frame_at, prior, evidence, logo_sizes)
    if logo_sizes:
        failures = [f"{tm:.3f}s source {source}, rendered {rendered}" for tm, source, rendered in logo_sizes
                    if not all(source) or not all(rendered) or any(abs(a - b) > 5 for a, b in zip(source, rendered))]
        check("logo_size", failures, len(logo_sizes))
    failed = sum(d > LIMIT for d, _ in rows)
    sampled = sum(np.isfinite(d) for d, _ in rows)
    results.append(("colour", len(rows) - failed, len(rows)))
    print(f"{'FAIL' if failed else 'PASS'} colour    {len(rows) - failed}/{len(rows)} within ΔE2000 {LIMIT}; {sampled}/{len(rows)} comparable")
    for distance, row in rows:
        if distance > LIMIT:
            print("      ", row)
    return rows


if __name__ == "__main__":
    stacked(signs)
    coverage()
    cps(signs)
    check("repeat", *visible_repetitions(ep.ass, signs, ass_seconds))
    contrast()
    card_size(signs)
    min_size(signs)
    scale()
    entry(signs)
    if ep.cfg["telop"].get("measured_layout"):
        bad, layout_count = verify_layout(ep, signs)
        check("layout", bad, layout_count)
        check("ink_overlap", *verify_collisions(ep, signs))
    plates()
    colours(signs)
    failed = [r for r in results if r[1] != r[2]]
    print("GATE", "FAILED" if failed else "PASSED", " ".join(f"{n} {p}/{t}" for n, p, t in results))
    sys.exit(1 if failed else 0)
