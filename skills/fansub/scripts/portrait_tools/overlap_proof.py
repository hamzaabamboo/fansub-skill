"""Runtime proof for every pair of simultaneous turns: render each affected stretch with the delivery pipeline
(compose.py pipe -> mpv/libass -> H.264) and check portraits and dialogue text at both turns' enter and exit frames.

Needs compose.py `ass` to have run (build/layout/composed.ass) and mpv on PATH. The composer is episode.json `composer` (relative to
$FANSUB_WORKSPACE) or the sibling compose.py. With --final the frames come from the delivered <stem>.mp4 instead of a fresh render.
Encoder: h264_videotoolbox as in render_composed.py, or libx264 with --x264; use the one the delivery used.
writes <episode>/build/turns/overlap_proof.tsv and overlap_proof.json (overlap_proof_final.* with --final)
usage: uv run --no-project --with numpy --with pillow python3 overlap_proof.py <episode_dir> [--final] [--x264]
"""
import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from portrait_common import OUT_H, OUT_W, cast_colours, composer_path, dialogue_events, end_card_spans, episode_context, frame_at, lit_portraits, probe_box, rate_of, ring_masks
from lifecycle import lit_end

PAD, JOIN = 0.3, 0.5
TEXT_PRESENT = 0.3
CROWD_MARGIN = 60
VIDEOTOOLBOX = ("h264_videotoolbox", "b=2000000,maxrate=2500000,allow_sw=0")
X264 = ("libx264", "crf=23,preset=veryfast,threads=2,maxrate=2500k,bufsize=5000k")


def overlapping_pairs(turns):
    ids = sorted(turns, key=lambda k: turns[k]["speech"])
    return [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:] if turns[b]["speech"][0] < turns[a]["speech"][1] - 0.001]


def sample_points(turns, pairs):
    samples = {}
    for a, b in pairs:
        enter = turns[b]["text"][0]
        leave = min(turns[a]["text"][1], turns[b]["text"][1])
        samples[a, b] = {"enter-1": enter - 1, "enter": enter, "mid": (enter + leave) // 2, "exit-1": leave - 1, "exit": leave}
    return samples


def merge_windows(turns, pairs, rate):
    windows = []
    for a, b in sorted(pairs, key=lambda p: turns[p[0]]["text"][0]):
        lo = max(0, min(turns[a]["text"][0], turns[b]["text"][0]) - round(PAD * rate))
        hi = max(turns[a]["text"][1], turns[b]["text"][1]) + round(PAD * rate)
        if windows and lo <= windows[-1][1] + round(JOIN * rate):
            windows[-1][1] = max(windows[-1][1], hi)
            windows[-1][2].append((a, b))
        else:
            windows.append([lo, hi, [(a, b)]])
    return windows


def grab(path, seek, wanted, scale=""):
    pick = "+".join(f"eq(n\\,{n})" for n in wanted)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-threads", "1", *seek, "-i", str(path), "-vf", f"select='{pick}'{scale}", "-fps_mode", "passthrough",
                          "-frames:v", str(len(wanted)), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, OUT_H, OUT_W, 3)
    assert len(frames) == len(wanted), (path.name, wanted, len(frames))
    return dict(zip(wanted, frames))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("episode", type=Path)
    p.add_argument("--final", action="store_true")
    p.add_argument("--x264", action="store_true")
    a = p.parse_args()
    ep, lay, key = episode_context(a.episode)
    rate = rate_of(ep)
    work = ep.build / "turns/proof"
    work.mkdir(parents=True, exist_ok=True)
    cues = {c["id"]: c for c in json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]}
    timing = {c["id"]: c for c in json.loads((ep.build / "timing_report.json").read_text(encoding="utf-8"))["cues"]}
    cards = end_card_spans(ep)
    order, colour, rings = lay["order"][key], cast_colours(lay), ring_masks(lay)
    composed = ep.build / "layout/composed.ass"
    events = [{"first": frame_at(e["start"], rate), "last": frame_at(e["end"], rate), "name": e["name"], "box": probe_box(e["x"], e["y"])} for e in dialogue_events(composed)]
    turns = {}
    for k, t in timing.items():
        c = cues[k]
        voices = c.get("voices", [c.get("speaker")])
        turns[k] = {"voices": {v for v in voices if v in colour}, "speech": (t["speech_start"], t["speech_end"]), "text": (frame_at(t["disp_start"], rate), frame_at(t["disp_end"], rate)),
                    "lit": (frame_at(t["disp_start"], rate), frame_at(lit_end(t, c.get("kind", "speech")), rate)), "name": "+".join(voices if isinstance(voices, list) else [voices]) or "Song"}
    for t in turns.values():
        t["events"] = [e for e in events if (e["first"], e["last"]) == t["text"] and e["name"] == t["name"]]
    pairs = overlapping_pairs(turns)
    samples = sample_points(turns, pairs)
    windows = merge_windows(turns, pairs, rate)
    codec, options = X264 if a.x264 else VIDEOTOOLBOX

    def render(lo, hi):
        out = work / f"{lo:06d}.mkv"
        first = float(lo / rate)
        pipe = subprocess.Popen([sys.executable, str(composer_path(ep)), str(ep.root), "pipe", str(ep.root / "cues.json"), "--timing", str(ep.build / "timing_report.json"),
                                 "--start", f"{first:.6f}", "--seconds", f"{float((hi - lo) / rate):.6f}"], stdout=subprocess.PIPE)
        subprocess.run(["mpv", "--no-config", "--no-audio", "--msg-level=all=error", f"--sub-file={composed}", "--sub-ass=yes", f"--sub-fonts-dir={ep.fonts}",
                        f"--sub-delay={-first:.6f}", f"--vf=scale={OUT_W}:{OUT_H}", f"--ovc={codec}", f"--ovcopts={options}", "--of=matroska", "-o", str(out), "-"], stdin=pipe.stdout, check=True)
        pipe.stdout.close()
        if pipe.wait():
            sys.exit(f"compose pipe failed at frame {lo}")
        return out

    def check(window):
        lo, hi, found = window
        wanted = sorted({n for p_ in found for n in samples[p_].values() if lo <= n < hi})
        seek = ["-ss", f"{max(0.0, float(lo / rate) - 0.012):.6f}"]
        video, offset = (ep.mp4, seek) if a.final else (render(lo, hi), [])
        frames = grab(video, offset, [n - lo for n in wanted])
        plain = grab(ep.video, seek, [n - lo for n in wanted], f",scale={OUT_W}:{OUT_H}")
        seen = {}
        for n in wanted:
            frame = frames[n - lo]
            zone = "end" if any(frame_at(s, rate) <= n < frame_at(e, rate) for s, e in cards) else "default"
            seen[n] = (lit_portraits(frame, rings[zone], order, colour), np.abs(frame.astype(int) - plain[n - lo].astype(int)).sum(axis=2) > 120)
        if not a.final:
            video.unlink()
        rows = []
        for x, y in found:
            for label, n in samples[x, y].items():
                if n not in seen:
                    continue
                lit, diff = seen[n]
                expected = set().union(*(t["voices"] for t in turns.values() if t["lit"][0] <= n < t["lit"][1]), set())
                text = []
                for k in (x, y):
                    on = turns[k]["text"][0] <= n < turns[k]["text"][1]
                    for e in turns[k]["events"]:
                        x0, y0, x1, y1 = e["box"]
                        crowded = any(o is not e and o["first"] <= n < o["last"] and o["box"][0] < x1 and x0 < o["box"][2] and o["box"][1] < y1 + CROWD_MARGIN and y0 - CROWD_MARGIN < o["box"][3] for o in events)
                        if not on and crowded:
                            continue
                        text.append((k, on, float(diff[y0:y1, x0:x1].mean())))
                rows.append({"a": x, "b": y, "point": label, "frame": n, "expected": sorted(expected), "lit": sorted(lit), "portraits_ok": expected == lit,
                             "text": [{"turn": k, "expected": on, "score": round(v, 3), "ok": (v >= TEXT_PRESENT) == on} for k, on, v in text]})
        return rows

    rows = []
    with ThreadPoolExecutor(1) as pool:
        for i, found in enumerate(pool.map(check, windows), 1):
            rows += found
            if i % 20 == 0 or i == len(windows):
                print(f"{ep.root.name} window {i}/{len(windows)}", flush=True)
    text = [t for r in rows for t in r["text"]]
    unmatched = [k for k, t in turns.items() if any(k in p_ for p_ in pairs) and not t["events"]]
    summary = {"pairs": len(pairs), "pairs_checked": len({(r["a"], r["b"]) for r in rows}), "windows": len(windows), "rendered_seconds": round(float(sum(h - l for l, h, _ in windows) / rate), 1),
               "samples": len(rows), "portraits_ok": sum(r["portraits_ok"] for r in rows), "text_checks": len(text), "text_ok": sum(t["ok"] for t in text),
               "text_present_min": min((t["score"] for t in text if t["expected"]), default=None), "text_absent_max": max((t["score"] for t in text if not t["expected"]), default=None),
               "turns_without_subtitle_event": unmatched}
    suffix = "_final" if a.final else ""
    (ep.build / f"turns/overlap_proof{suffix}.tsv").write_text("a\tb\tpoint\tframe\texpected_portraits\tlit_portraits\tportraits_ok\ttext_checks\n" + "".join(
        f"{r['a']}\t{r['b']}\t{r['point']}\t{r['frame']}\t{'+'.join(r['expected']) or '-'}\t{'+'.join(r['lit']) or '-'}\t{int(r['portraits_ok'])}\t"
        f"{' '.join(t['turn'] + ':' + str(int(t['expected'])) + ':' + str(t['score']) for t in r['text'])}\n" for r in rows), encoding="utf-8")
    (ep.build / f"turns/overlap_proof{suffix}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    for r in [r for r in rows if not r["portraits_ok"] or not all(t["ok"] for t in r["text"])][:25]:
        print(r["a"], r["b"], r["point"], r["frame"], "portraits", r["expected"], r["lit"], "text", [(t["turn"], t["expected"], t["score"]) for t in r["text"] if not t["ok"]])


if __name__ == "__main__":
    main()
